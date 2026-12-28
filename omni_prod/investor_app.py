from __future__ import annotations
from decimal import Decimal
import sys
import hashlib
import re
import logging
import os
import shutil
import hmac
import io
import uuid
import zipfile
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, StreamingResponse, Response, JSONResponse
from pydantic import BaseModel, Field, PrivateAttr

from . import preview_build_queue
from .agent_team import plan_team
from .auth import verify_token, AuthError
from .metrics import MetricsRegistry
from .observability import configure_observability
from .web_security import configure_web_security
from .autonomous_agents import ArchitectAgent, ChangeClassifierAgent, GeneratorAgent, RepairAgent
from .autonomous_core import AutonomousProductEngine
from .benchmark_suite import CASES
from .billing import classify_charge
from .demo_project import demo_spec, create_demo_repository, StaticDemoVerifier
from .design_system import derive_tokens, anti_template_fingerprint
from .game_pipeline import engine_plan
from .integrations import catalog as integration_catalog
from .international_readiness import payload as international_payload
from .i18n import SUPPORTED_LOCALES
from .mobile_pipeline import build_plan as mobile_build_plan
from .modification_repository import PostgresModificationRepository
from .native_source import android_project, ios_project, game_project, omni_android_release_project
from .product_evolution import ProductEvolutionAgent
from .remote_sandbox import RemoteSandboxConfig, RemoteSandboxRepositoryExecutor
from .model_runtime_config import ModelRuntimeConfig
from .planning import feasibility_words as FW     # warehouse 132: a finding is said in the customer's words
from .provider_contracts import ProviderQuote
from .provider_pricing import aggregate_build_quote, enforce_margin_floor
from .project_memory import ProjectMemory
from .quality_gate import assess_repository
from .readiness import readiness_payload
from .routed_gateway import ProviderRoute, RoutedModelGateway
from .sandbox import SandboxLimits
from .sandbox_executor import SandboxRepositoryExecutor
from .security_testing import hostile_repository_scan
from .spec_repository import PostgresSpecRepository, SpecNotFound
from .specialist_agents import MultiAgentReviewTeam
from .workspace import ProjectWorkspace
from .unified_engine import UnifiedOmniEngine
from .v26_platform import V26UniversalPlatform
from .v27_platform import V27UniversalPlatform
from .v28_platform import V28Platform
from .integration_center import IntegrationCenter
from .pricing import CostClass, catalog_payload
from .customer_views import strip_internal_economics, unpriced_capabilities
from .creator_accounts import PostgresAccountService
from .creator_profiles import MemoryProfileRepository, PostgresProfileRepository, ProfileError, ProfileNotReady, ProfileService
from .creator_profiles import validate as validate_profile
from .subscription_store import PostgresSubscriptionService
from .db import DatabasePool
from . import idle_gate
from .queueing import PREVIEW_QUEUE, build_job_timeout, enqueue_build, preview_host_queue
from .storage import S3ArtifactStore
from .job_repository import PostgresBuildRepository
from .project_lifecycle import (ProjectBusyError, ProjectLifecycleError, RestoreExpiredError, after_deletion,
                                hold_live_project)
from .build_contract import BuildContractStatus
from .build_contract_repository import MemoryBuildContractRepository, PostgresBuildContractRepository
from .build_contract_repository import BuildContractNotFound
from .idempotency import request_fingerprint, validate_key
from .creator_plan import PlanBusy, build_plan_preview
from .browser_session import SessionTokenError, browser_session_readiness, cookie_settings, extract_session_token
from .providers.managed_web_saas import managed_web_saas_readiness
from .providers.image_provider import build_image_quote_resolver, image_provider_readiness
from .providers.managed_web_saas import build_managed_web_saas_provisioner
from .build_cost_plan import CostQuoteUnknown, build_economics_quote, collect_build_cost_inputs
from .infrastructure_provisioner import (
    InfrastructureProvisioningService, MemoryInfrastructureBindingRepository, PostgresInfrastructureBindingRepository)
from .product_architect import ProductArchitect
from .capability_repository import PostgresCapabilityRepository
from .capability_registry import CapabilityRegistry
from .capabilities import CapabilityStatus
from .preview_repository import DEFAULT_TTL_SECONDS as _PREVIEW_DEFAULT_TTL, PostgresPreviewRepository
from .discovery import BUILD_PROMPT_MAX as _PROMPT_MAX   # the plan and build `prompt` bound (review B1, 2026-11-26)
from .preview_runtime import (NotPreviewable, PreviewBackendUnavailable, ensure_durable_workspace,
                              external_preview_url, parse_preview_contract, parse_web_saas_acceptance_plan)
from .rights_ip import JURISDICTIONS
from .universal_brain import OmniUniversalBrain
from .brand_clearance import brand_readiness
from .ui_translations import ui_translation_payload
from .stripe_billing import StripeCheckoutClient, StripeSubscriptionWebhookProcessor, StripeBillingError, verify_stripe_signature
from .launch_readiness_v28 import launch_readiness_payload
from .brand_native_clients import android_client, ios_client
from .rate_limits import RateLimited as _RateLimited, RESET_ANSWER_SECONDS, answers_no_sooner_than, install as install_rate_limits, store_for as rate_limit_store

from .secret_redaction import install_log_redaction
install_log_redaction()        # C27: every log record of the API process goes through the single redaction layer
app = FastAPI(title='148AI', version='28.0.0')
# Rate limits (the owner, 2026-11-26): every limited route, its limit and the reason are in omni_prod/rate_limits.py.
# Added before every other middleware, so it is the innermost one: a 429 or a 503 still gets the request id, CORS and the
# security headers. The store is the account database (_v28_pool, made further down), taken on the first limited request.
_rate_limiter = install_rate_limits(app, store_factory=lambda: rate_limit_store(_v28_pool),
                                    secret_factory=lambda: _control_plane_secret())
_metrics=MetricsRegistry()
configure_observability(app,_metrics)
_PRODUCTION = os.getenv('OMNI_ENV','development')=='production'
_ALLOWED_ORIGINS = tuple(configure_web_security(app,raw_origins=os.getenv('OMNI_ALLOWED_ORIGINS','http://127.0.0.1:8000,http://localhost:8000'),production=_PRODUCTION) or ())

_PUBLIC_PREFIXES=('/api/v26/auth/','/api/v27/auth/','/api/v28/auth/','/api/v28/pricing','/api/v28/brand/readiness','/api/v28/launch/readiness','/api/v28/ui/translations','/api/v28/billing/stripe/webhook','/api/v28/deployment','/api/status','/api/international/readiness','/api/integrations','/api/benchmark/catalog','/api/targets/','/api/source/','/api/v28/source/','/api/agent-team','/_omni/metrics','/api/live/')
@app.middleware('http')
async def production_auth(request:Request,call_next):
    if os.getenv('OMNI_ENV','development')=='production' and request.url.path.startswith('/api/') and not any(request.url.path==p or (p.endswith('/') and request.url.path.startswith(p)) for p in _PUBLIC_PREFIXES):
        raw=request.headers.get('authorization','')
        if not raw.startswith('Bearer '):
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'authentication required'},status_code=401)
        try:
            claims=verify_token(raw[7:],secret=os.getenv('OMNI_SECRET_KEY',''))
            request.state.auth=claims
        except AuthError:
            from fastapi.responses import JSONResponse
            return JSONResponse({'detail':'invalid authentication'},status_code=401)
    return await call_next(request)
# The owner's restaurant brief, 2026-12-05 16:49-16:50Z: photos/choice, logo/choice and the conversation answered 500 and
# Vercel's runtime log kept only "Exception in ASGI application" -- the traceback is printed on many lines and the log
# showed none of them, so the cause could not be read. Every unhandled error now leaves ONE line with its route and its
# whole traceback (redacted), and is raised on unchanged.
@app.middleware('http')
async def unhandled_error_line(request:Request,call_next):
    try:
        return await call_next(request)
    except Exception:
        import logging, traceback
        from .secret_redaction import redact
        # 2026-12-05: Vercel cut the line before its end, so the cause was lost; the root error and its last frames
        # come FIRST now, the whole traceback after them.
        logging.getLogger('omni_prod.unhandled').error('UNHANDLED_ERROR %s %s :: ROOT %s :: %s', request.method,
                                                       request.url.path, root_error_line(sys.exc_info()[1]),
                                                       redact(traceback.format_exc()).replace('\n', ' | '))
        raise


def root_error_line(exc: BaseException, frames: int = 3) -> str:
    """'Type @ file:line < ...: message' of the deepest cause, then ' :: RAISED ...' of the error that was raised when it
    differs; one line, redacted, never raising.

    Walks exception groups (first member) and `__cause__`. Starlette's BaseHTTPMiddleware re-raises every error
    `from app_exc.__cause__ or app_exc.__context__` (starlette/middleware/base.py:168), so on the real path an implicit
    context arrives as a cause, and `from None` is not visible here: neither "deepest" nor "outermost" is right every time
    (a missed cache key handled before a failed database call), so both are written (review of #681). Each error is
    visited once; a chain cut at 20 says so. `@ where` comes before the message, so a redaction that runs to the end of
    the record (a cookie, a PEM block) cannot erase it."""
    try:
        import traceback
        from .secret_redaction import redact

        def show(e: BaseException) -> str:
            try:
                msg = str(e)
            except Exception:
                msg = '<message unavailable>'
            tb = traceback.extract_tb(e.__traceback__)[-frames:][::-1]
            where = ' < '.join(f'{"/".join(f.filename.split("/")[-2:])}:{f.lineno}' for f in tb)
            text = redact(f'{type(e).__name__} @ {where}: {msg}').replace('\r', ' ').replace('\n', ' | ')
            return text[:300]

        raised, seen, cut = None, {id(exc)}, False
        while True:
            if raised is None and not isinstance(exc, BaseExceptionGroup):
                raised = exc
            if len(seen) >= 20:
                cut = True
                break
            inner = getattr(exc, 'exceptions', None)
            nxt = inner[0] if isinstance(exc, BaseExceptionGroup) and inner else exc.__cause__
            if nxt is None:
                break
            if id(nxt) in seen:                  # starlette re-raises a group's member "from" the group: name the member
                if isinstance(exc, BaseExceptionGroup):
                    exc = nxt
                break
            seen.add(id(nxt)); exc = nxt
        line = show(exc) + (' (chain cut at 20)' if cut else '')
        if raised is not None and raised is not exc:
            line += ' :: RAISED ' + show(raised)
        return line
    except Exception as failure:                                          # the error line must never cost the error itself
        return f'<root not readable: {type(failure).__name__}>'


# Audit 2026-10-10: legacy in-process paths (template "builds", an in-memory
# hosted runtime, canned source templates, a file patch that skips every gate)
# must not be reachable on staging/production even if the durable backend is
# misconfigured. They stay available for local development only.
_LEGACY_PREFIXES=('/hosted/','/runtime/','/api/source/','/api/v25/source/')
_LEGACY_PATCH=re.compile(r'^/api/v2[5-8]/projects/[^/]+/patch$')

def _legacy_refused()->bool:
    if os.getenv('OMNI_ENV','development').strip().lower() in ('staging','production'):
        return True
    # S4.5 review of 0384bbb: Vercel production runs without OMNI_ENV, so the refusal followed the S3 workspace alone and
    # an incomplete S3 configuration opened the unscoped in-process demo store. Any Vercel deployment refuses; only local
    # development (VERCEL_ENV unset or 'development') keeps these paths, and an unknown value refuses (fails closed).
    if os.getenv('VERCEL_ENV','').strip().lower() not in ('','development'):
        return True
    return _async_build_mode()

@app.middleware('http')
async def legacy_paths_guard(request:Request,call_next):
    path=request.url.path
    if (path.startswith(_LEGACY_PREFIXES) or _LEGACY_PATCH.match(path)) and _legacy_refused():
        from fastapi.responses import JSONResponse
        return JSONResponse({'error':'legacy_path_disabled',
                             'message':'This legacy path is not part of the verified build pipeline and is disabled here. '
                                       'Changes go through POST /api/v28/projects/{project_id}/modifications.'},status_code=410)
    return await call_next(request)
_workspace=ProjectWorkspace()
_memory=ProjectMemory()

def _generated_runtime_secret()->str:
    value=os.getenv('OMNI_GENERATED_APP_TOKEN_SECRET') or os.getenv('OMNI_SECRET_KEY')
    if value: return value
    if os.getenv('OMNI_ENV','development')=='production':
        raise RuntimeError('OMNI_GENERATED_APP_TOKEN_SECRET or OMNI_SECRET_KEY is required in production')
    return 'v25-generated-dev-'+'x'*40

def _control_plane_secret()->str:
    value=os.getenv('OMNI_SECRET_KEY')
    if value: return value
    if os.getenv('OMNI_ENV','development')=='production':
        raise RuntimeError('OMNI_SECRET_KEY is required for creator/control-plane authentication in production')
    return 'v27-control-dev-'+'c'*40

_unified=UnifiedOmniEngine(token_secret=_generated_runtime_secret())
_v26=V26UniversalPlatform(token_secret=_control_plane_secret(),generated_app_token_secret=_generated_runtime_secret())
_v27=V27UniversalPlatform(token_secret=_control_plane_secret(),generated_app_token_secret=_generated_runtime_secret())
_v28_pool=None
def _build_v28_platform():
    # M1 Revision 2: wire a durable PostgresProjectWorkspace onto the engine
    # when postgres persistence AND S3-compatible object storage are both
    # configured. This is additive to the existing function rather than the
    # pasted patch's full replacement, which introduced a second, incompatible
    # _build_v28_platform(db_pool=None, artifact_store=None) signature and
    # never actually constructed an artifact store anywhere. Left un-configured
    # (no OMNI_S3_* vars), V28Platform keeps its existing in-memory
    # ProjectWorkspace default -- durable Postgres build/reservation state is
    # still real, but committed repository content is not yet durable. This
    # is reported as PARTIAL, not silently upgraded to LIVE.
    global _v28_pool
    mode=os.getenv('OMNI_CREATOR_PERSISTENCE','memory').strip().lower()
    if os.getenv('OMNI_ENV','development')=='production' and mode!='postgres':
        raise RuntimeError(f"OMNI_CREATOR_PERSISTENCE must be 'postgres' when OMNI_ENV=production "
                           f"(got {mode!r}; unset means 'memory', which loses accounts and sessions on every "
                           f"restart). Valid values: 'postgres' (production), 'memory' (development only).")
    if mode=='postgres':
        database_url=os.getenv('OMNI_DATABASE_URL','').strip()
        if not database_url:
            raise RuntimeError('OMNI_DATABASE_URL required when OMNI_CREATOR_PERSISTENCE=postgres')
        _v28_pool=DatabasePool(database_url)
        accounts=PostgresAccountService(token_secret=_control_plane_secret(),pool=_v28_pool)
        subscriptions=PostgresSubscriptionService(pool=_v28_pool)
        plat=V28Platform(token_secret=_control_plane_secret(),generated_app_token_secret=_generated_runtime_secret(),account_service=accounts,subscription_service=subscriptions)
        s3_endpoint=os.getenv('OMNI_S3_ENDPOINT','').strip()
        s3_bucket=os.getenv('OMNI_S3_BUCKET','').strip()
        s3_access_key=os.getenv('OMNI_S3_ACCESS_KEY','').strip()
        s3_secret_key=os.getenv('OMNI_S3_SECRET_KEY','').strip()
        if s3_endpoint and s3_bucket and s3_access_key and s3_secret_key:
            from .workspace import PostgresProjectWorkspace
            artifact_store=S3ArtifactStore(endpoint=s3_endpoint,bucket=s3_bucket,access_key=s3_access_key,secret_key=s3_secret_key)
            plat.engine.workspace=PostgresProjectWorkspace(_v28_pool,artifact_store)
        return plat
    return V28Platform(token_secret=_control_plane_secret(),generated_app_token_secret=_generated_runtime_secret())
_v28=_build_v28_platform()
# The profile of each account (migration 054): PostgreSQL where the accounts are, memory where they are (development).
_profiles=ProfileService(PostgresProfileRepository(_v28_pool) if _v28_pool is not None else MemoryProfileRepository())

def _founder(account_id) -> bool:
    from .pricing import m5_founder_account
    return m5_founder_account(account_id)


def _m5_build_economics_quote(plan, *, credits: int, cost_inputs=None, with_components: bool = False, funding: str | None = None,
                              cost_class=None, founder: bool = False):
    """Conservative pre-execution variable-cost authorization for M5 builds.

    The external model budget is already a whole-build ceiling (including repair
    calls), so it is represented as one provider maximum rather than a per-call
    guess. Infrastructure reserve is explicit and server-configurable.

    M5 remediation: ``cost_inputs`` (from omni_prod.build_cost_plan) adds the
    required paid capability quotes and generated-app infrastructure maxima to
    the same quote, so one reservation covers every paid external effect.
    Called without it, the result is identical to the Task 10 quote.

    CEO 2026-10-19: with ``cost_class`` the model budget is that class's cap
    (pricing.m5_class_llm_cap), clipped so the whole quote still clears the
    60% margin floor; it is never refused for the cap itself. Without
    ``cost_class`` the legacy environment budget is used unchanged.
    """
    from .pricing import MARGIN_FLOOR_EXEMPT_PLANS, m5_class_llm_cap
    cfg = ModelRuntimeConfig.from_env()
    provider_budget = Decimal(str(cfg.policy.external_budget_usd))
    infra_est = Decimal(os.getenv('OMNI_BUILD_INFRA_ESTIMATED_USD', '0'))
    infra_max = Decimal(os.getenv('OMNI_BUILD_INFRA_MAX_USD', str(infra_est)))
    retry_reserve = Decimal(os.getenv('OMNI_BUILD_RETRY_RESERVE_USD', '0'))
    exempt = getattr(plan, 'code', None) in MARGIN_FLOOR_EXEMPT_PLANS

    revenue_basis = None
    minimum_margin = None
    if getattr(plan, 'monthly_price_usd', None) not in (None, Decimal('0')) and getattr(plan, 'included_credits', 0):
        revenue_basis = (Decimal(plan.monthly_price_usd) * Decimal(int(credits)) / Decimal(int(plan.included_credits)))
        configured_margin = Decimal(os.getenv('OMNI_MIN_BUILD_VARIABLE_MARGIN', '0.60'))
        if not configured_margin.is_finite() or not Decimal('0') <= configured_margin < Decimal('1'):
            raise PermissionError('invalid build margin policy')
        # Operators may tighten the policy, never lower the v1 target. This
        # guards conservative variable cost; it is not realized-profit evidence.
        minimum_margin = max(Decimal('0.60'), configured_margin)

    def _quote(llm_budget):
        llm = () if llm_budget <= 0 else (ProviderQuote(
            provider='model-router', capability_key='software.code.generate',
            estimated_cost_usd=Decimal('0'), maximum_cost_usd=llm_budget,
            pricing_version='runtime-model-policy-v1', unit_name='build-budget', units=Decimal('1'),
        ),)
        return build_economics_quote(
            llm_quotes=llm, cost_inputs=cost_inputs,
            platform_infrastructure_estimated_usd=infra_est, platform_infrastructure_maximum_usd=infra_max,
            retry_reserve_usd=retry_reserve, revenue_usd=revenue_basis, minimum_margin=minimum_margin,
        )

    budget_basis = 'environment'
    class_cap = None
    if cost_class is not None:
        from .pricing import m5_llm_budget
        class_cap = m5_class_llm_cap(cost_class)
        non_llm = Decimal('0')
        if revenue_basis is not None and funding != 'internal_qa' and not exempt:
            others, _ = _quote(Decimal('0'))
            non_llm = others.total_authorized_variable_usd
        provider_budget, budget_basis = m5_llm_budget(
            plan, cost_class, credits, non_llm_usd=non_llm,
            minimum_margin=minimum_margin if minimum_margin is not None else Decimal('0.60'),
            internal_qa=funding == 'internal_qa')

    unlimited = False
    nightly = False
    if founder:   # CEO 2026-11-08: founder test builds, paid by us, measured; never a customer price
        from .pricing import FOUNDER_SAFETY_BUILD_USD, founder_no_build_limit_enabled, m5_founder_build_budget
        from .pricing import nightly_selftest_build
        nightly = nightly_selftest_build()   # explicit: only the self-test container sets OMNI_NIGHTLY_SELFTEST=1
        unlimited = founder_no_build_limit_enabled() and not nightly
        if unlimited:   # the owner 2026-11-26: no money limit on his builds; the safety bound only (pricing.py)
            provider_budget, budget_basis = FOUNDER_SAFETY_BUILD_USD, 'founder_safety_bound'
        else:
            provider_budget, budget_basis = m5_founder_build_budget(), 'founder_test'
    quote, components = _quote(provider_budget)
    if cost_class is not None:
        components = {**components, 'cost_class': getattr(cost_class, 'value', str(cost_class)),
                      'llm_class_cap_usd': str(class_cap), 'llm_budget_basis': budget_basis}
    if founder:
        components = {**components, 'founder_test': True}
        if nightly:   # the owner 2026-11-30: the limit applies only to Claude's own self-test builds; the worker reads this
            components = {**components, 'nightly_selftest': True}
    if unlimited:
        from .pricing import founder_safety_bounds
        components = {**components, 'founder_no_build_limit': True, 'safety_bounds': founder_safety_bounds()}
    if funding == 'internal_qa' or exempt or founder:
        # Internal QA builds have no customer revenue by definition; they are
        # authorized against the internal QA caps (omni_prod.qa_budget) instead
        # of the margin floor. The caller must run authorize_qa_build().
        # Margin-exempt plans (Enterprise) are priced by contract.
        pass
    elif revenue_basis is None:
        if quote.total_authorized_variable_usd > 0:
            raise PermissionError('zero/unknown revenue plan cannot authorize paid variable build cost')
    else:
        enforce_margin_floor(quote)
    return (quote, components) if with_components else quote


def _m5_build_idempotency_fingerprints(*, account_id, internal_project_id, public_project_id,
                                       prompt, target_markets, contract_id, contract_fingerprint,
                                       economics_quote, cost_class, credits, plan_code, funding_source,
                                       funding_policy, rights_evidence, branding_visible, white_label_name,
                                       resume_from_build_id=None, quote_fingerprint_version=2, quote_category='build'):
    quote_fingerprint = request_fingerprint({
        'fingerprint_version': f'quote-fingerprint/{quote_fingerprint_version}',
        'category': quote_category,
        'build_contract': {'id': contract_id, 'fingerprint': contract_fingerprint},
        'economics_quote': economics_quote,
        'cost_class': cost_class,
        'credits': credits,
        'plan_code': plan_code,
        'funding_source': funding_source,
        'funding_policy': funding_policy,
    })
    build_request_fingerprint = request_fingerprint({
        'fingerprint_version': 'build-request/1',
        'account_id': account_id,
        'internal_project_id': internal_project_id,
        'public_project_id': public_project_id,
        'prompt': prompt,
        'target_markets': list(target_markets),
        'build_contract': {'id': contract_id, 'fingerprint': contract_fingerprint},
        'quote_fingerprint': quote_fingerprint,
        'rights_evidence': rights_evidence,
        'branding_visible': branding_visible,
        'white_label_name': white_label_name,
        'resume_from_build_id': resume_from_build_id,
    })
    return build_request_fingerprint, quote_fingerprint, quote_fingerprint_version


def _m5_cost_inputs(contract, *, tenant_id: str, project_id: str):
    """Price everything the Build Contract requires (raises CostQuoteUnknown)."""
    image_resolver = build_image_quote_resolver()
    infrastructure = InfrastructureProvisioningService(
        provisioner=build_managed_web_saas_provisioner(),
        repository=(PostgresInfrastructureBindingRepository(_v28_pool) if _v28_pool is not None
                    else MemoryInfrastructureBindingRepository()),
    )
    return collect_build_cost_inputs(
        contract,
        capability_assignments=image_resolver(contract.capability_plan),
        infrastructure_quotes=infrastructure.cost_quotes(
            contract, tenant_id=tenant_id, project_id=project_id,
            environment=os.getenv('OMNI_GENAPP_BUILD_ENVIRONMENT', 'preview')),
        require_capability_quotes=True, require_infrastructure_quotes=True,
    )

class M5BuildContractBlocked(RuntimeError):
    def __init__(self, contract):
        super().__init__("build contract contains unresolved material questions")
        self.contract = contract


def _approval_required() -> bool:
    """Directive 2026-10-09 §5: a direct API call does not bypass approval.
    On by default; OMNI_REQUIRE_APPROVAL=0 only for tests of older paths."""
    return os.getenv('OMNI_REQUIRE_APPROVAL', '1') != '0'


class _DuplicateApproval(Exception):
    """Rolls back the reservation transaction when the approved contract
    already has a queued/running/ready build (returned instead)."""


def _m5_resolve_build_contract(*, repository, architect, project_id: str, prompt: str, requested_contract_id: str | None):
    """Return the immutable contract revision that binds a durable build.

    Existing contract IDs are authoritative: the mutable request prompt is not
    allowed to replace their intent. New intent creates a new append-only
    revision. A non-READY contract is durable evidence but cannot reserve or
    enqueue paid work.
    """
    if requested_contract_id:
        try:
            contract = repository.get(requested_contract_id, project_id=project_id)
        except (ValueError, BuildContractNotFound) as exc:
            # S4.5 (2026-11-26): an id that names no contract of THIS project (unknown, or another project's) is the
            # same refusal as a stored plan that no longer verifies -- it used to be a 500 (unknown) and a 403 that
            # confirmed the id existed elsewhere (another project's).
            # A stored contract that no longer verifies (e.g. saved before the
            # 2026-10-08 title-normalisation fix) is never built; the client
            # asks for a fresh plan instead of getting an HTTP 500.
            raise HTTPException(409, detail={'error': 'build_contract_invalid',
                                             'message': 'This plan can no longer be used. Request the plan again.'}) from exc
    else:
        latest = repository.latest(project_id)
        next_version = 1 if latest is None else latest.contract_version + 1
        contract = architect.compile(prompt, project_id=project_id, contract_version=next_version)
        repository.save(contract)
    if contract.status != BuildContractStatus.READY:
        raise M5BuildContractBlocked(contract)
    if not contract.verify_fingerprint():
        raise ValueError("build contract fingerprint is invalid")
    return contract


def _async_build_mode()->bool:
    """M1 blocker resolution: True when this deployment runs the durable
    async pipeline end to end -- Postgres persistence AND a durable (S3-backed)
    project workspace shared by API and workers. In that mode the async flow
    (POST /api/v28/projects/{id}/builds + worker) *replaces* every route that
    runs a build synchronously inside the API process; those return 410 so
    none of them survives as an unbilled, ungated shadow path. Outside that
    mode (local demo / memory persistence) the legacy routes are unchanged."""
    if os.getenv('OMNI_CREATOR_PERSISTENCE','memory').strip().lower()!='postgres' or _v28_pool is None:
        return False
    try:
        ensure_durable_workspace(_v28.engine.workspace)
    except PreviewBackendUnavailable:
        return False
    return True

def _reject_unbacked_publish()->None:
    """Directive 2026-10-09 §3/§21 (gap map #11): the legacy promote routes
    keep a 'deployment' in a dict inside one serverless invocation. That is
    not publishing; in the durable deployment it is refused instead of
    returning a success nobody can reach."""
    if _legacy_refused():
        raise HTTPException(501, {'error': 'publish_not_available',
                                  'message': 'Publishing to a live address is not available in this version. '
                                             'Use the preview and the ZIP export.'})

def _reject_legacy_sync_build()->None:
    if _legacy_refused():
        raise HTTPException(410,'Synchronous builds are disabled in this deployment. Use POST '
                                '/api/v28/projects/{project_id}/builds (durable async pipeline) and poll '
                                'GET /api/v28/projects/{project_id}/builds/{build_id}.')


def _m5_status_payload() -> dict:
    persistence = os.getenv('OMNI_CREATOR_PERSISTENCE', 'memory').strip().lower() or 'memory'
    durable = _async_build_mode()
    blockers = ['external_proof_required']
    if not durable:
        blockers.insert(0, 'durable_postgres_s3_backend_required')
    return {
        'milestone': 'M5',
        'status': 'M5_PARTIAL',
        'persistence': persistence,
        'durable_async_build_path': '/api/v28/projects/{project_id}/builds',
        'legacy_sync_builds_disabled_when_durable': True,
        'staging_ready': False,
        'production_ready': False,
        'blockers': blockers,
        'generated_app_infrastructure': managed_web_saas_readiness(),
        'browser_session': browser_session_readiness(production=_PRODUCTION),
        'image_provider': image_provider_readiness(),
        'truth_note': 'M5 remains partial until all M5 gates and required external staging proofs pass.',
    }

def _require_durable_backend(purpose:str)->None:
    if os.getenv('OMNI_CREATOR_PERSISTENCE','memory').strip().lower()!='postgres' or _v28_pool is None:
        raise HTTPException(503,f'{purpose} requires OMNI_CREATOR_PERSISTENCE=postgres')
    try:
        ensure_durable_workspace(_v28.engine.workspace,purpose=purpose)
    except PreviewBackendUnavailable as exc:
        raise HTTPException(503,str(exc)) from exc
_integrations_v28=IntegrationCenter()

_SENSITIVE_RESPONSE_KEYS = ('secret', 'token', 'api_key', 'apikey', 'authorization', 'password', 'credential')

def _redact_truth_payload(value):
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            lowered = str(key).lower()
            if any(marker in lowered for marker in _SENSITIVE_RESPONSE_KEYS):
                result[key] = '[REDACTED]'
            else:
                result[key] = _redact_truth_payload(item)
        return result
    if isinstance(value, (list, tuple)):
        return [_redact_truth_payload(item) for item in value]
    return value

def _capability_truth_rows() -> list[dict]:
    registry = CapabilityRegistry()
    rows = []
    for definition in registry.all():
        rows.append({
            'key': definition.key,
            'family': definition.family,
            'description': definition.description,
            'provider_backed': definition.provider_backed,
            'dependencies': list(definition.dependency_keys),
            'artifact_kinds': list(definition.artifact_kinds),
            'status': _integrations_v28.capability_status(definition).value,
        })
    return rows

_stripe_webhooks_v28=StripeSubscriptionWebhookProcessor(_v28.subscriptions)

class PromptRequest(BaseModel):
    prompt: str = Field(min_length=3,max_length=8000)
    project_id: str = Field(default='demo-project',min_length=1,max_length=120)

class ChangeRequest(BaseModel):
    category: str
    estimated_compute_units: int=1

class V25PatchRequest(BaseModel):
    files: list[dict]
    message: str = 'change request'

class RuntimeRegisterRequest(BaseModel):
    email: str
    password: str = Field(min_length=8,max_length=256)

class RuntimeLoginRequest(BaseModel):
    email: str
    password: str = Field(min_length=8,max_length=256)

class RuntimeDataRequest(BaseModel):
    payload: dict


class V26AuthRequest(BaseModel):
    email: str = Field(min_length=5,max_length=320)
    password: str = Field(min_length=10,max_length=256)
    # The first name asked at sign-up; read only by POST /api/v28/auth/register (login and the older generations ignore it, as they
    # ignore any unknown key). Optional so an older client still registers: absent means no profile row is written and the
    # customer is asked once after signing in, never given an invented name.
    display_name: str | None = None

class V28ProfileRequest(BaseModel):
    """PUT replaces the whole profile: all three keys are required (null clears the two optional ones), so a missing key
    is an error and never a silent clear. An unknown key is refused."""
    model_config = {'extra': 'forbid'}
    display_name: str
    preferred_lang: str | None
    business_name: str | None

class V26ProjectCreateRequest(BaseModel):
    title: str = Field(min_length=1,max_length=120)

class V26BuildRequest(BaseModel):
    prompt: str = Field(min_length=3,max_length=12000)

class V26RestoreRequest(BaseModel):
    version_id: str = Field(min_length=1,max_length=160)

class V27BuildRequest(BaseModel):
    prompt: str = Field(min_length=3,max_length=_PROMPT_MAX)
    target_markets: list[str] = Field(default_factory=lambda:['US','EU','IL'])
    build_contract_id: str | None = Field(default=None, min_length=1, max_length=160)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=160)
    # Directive 2026-10-09 §5: the server-bound approval this build consumes.
    approval_id: str | None = Field(default=None, min_length=1, max_length=80)
    resume_from_build_id: str | None = Field(default=None, min_length=1, max_length=160)

class V27RightsEvidenceRequest(BaseModel):
    right_kind: str
    subject: str = Field(min_length=1,max_length=160)
    evidence_type: str = Field(min_length=1,max_length=120)
    scope: str = Field(min_length=1,max_length=500)
    source_reference: str = Field(default='',max_length=1000)

class V27RightsReviewRequest(BaseModel):
    evidence_id: str = Field(min_length=1,max_length=120)
    reviewer_note: str = Field(default='',max_length=1000)

class V27OriginalizeRequest(BaseModel):
    prompt: str | None = Field(default=None,max_length=12000)

class V27CompanySignal(BaseModel):
    kind: str = Field(min_length=1,max_length=80)
    title: str = Field(min_length=1,max_length=300)
    severity: str = Field(default='medium',max_length=20)
    detail: str = Field(default='',max_length=4000)
    source: str = Field(default='system',max_length=120)

class V27CompanyTriageRequest(BaseModel):
    signals: list[V27CompanySignal] = Field(default_factory=list,max_length=200)

class V27CEOBriefRequest(BaseModel):
    signals: list[V27CompanySignal] = Field(default_factory=list,max_length=200)
    metrics: dict = Field(default_factory=dict)
    max_priorities: int = Field(default=7,ge=1,le=20)

class V27ReleaseCouncilRequest(BaseModel):
    gates: dict
    founder_public_launch_approved: bool = False

class V28BrandingRequest(BaseModel):
    visible: bool | None = None
    white_label_name: str | None = Field(default=None,max_length=80)

class V28UsageQuoteRequest(BaseModel):
    cost_class: str = Field(default='standard')
    credits: int = Field(default=1,ge=0,le=100000)
    category: str = Field(default='new_build',max_length=80)
    estimated_provider_cost_usd: str | None = None

class V28PlanAdminRequest(BaseModel):
    user_id: str = Field(min_length=1,max_length=160)
    plan: str = Field(min_length=1,max_length=40)

class V28ModificationRequest(BaseModel):
    followup: str = Field(min_length=3,max_length=12000)
    target_markets: list[str] = Field(default_factory=lambda:['US','EU','IL'])
    # Visual edit (directive 2026-10-11): the element picked in the preview and,
    # when locate() listed several, the candidate the person chose.
    target: dict | None = None
    attachment_ids: list[str] = Field(default_factory=list, max_length=20)   # = attachments.MAX_PER_MESSAGE
    # warehouse 124: apply the exact fix a screenshot round stored (its fingerprint); the edits are the server's own record,
    # never the browser's
    shot_fix: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')
    # customer_files: "put it in the site now" on a file's card: code places the files as chosen; no model, no credits
    customer_files: bool = False
    _files_free: bool = PrivateAttr(default=False)      # set by the server only, never read from the body
    # customer_files: the customer answered the files question with "my request is not about the files"
    keep_files: bool = False
    # own_pictures: the place the customer chose from the question's list (it must be a place of this version's pages)
    picture_place: str | None = Field(default=None, max_length=200)
    _own_free: bool = PrivateAttr(default=False)        # set by the server only, never read from the body

class V28ModificationAcceptRequest(BaseModel):
    force: bool = False
    message: str = Field(default='modification accepted',max_length=500)

class V28ModificationRejectRequest(BaseModel):
    reason: str = Field(default='',max_length=1000)

class V28RollbackRequest(BaseModel):
    target_version_id: str = Field(min_length=1,max_length=160)
    message: str = Field(default='rollback',max_length=500)

class V28CheckoutRequest(BaseModel):
    plan: str = Field(min_length=1,max_length=40)

class V28VerifyEmailRequest(BaseModel):
    token: str = Field(min_length=16,max_length=512)

class V28PasswordResetRequest(BaseModel):
    email: str = Field(min_length=3,max_length=320)

class V28PasswordResetConfirmRequest(BaseModel):
    token: str = Field(min_length=16,max_length=512)
    new_password: str = Field(min_length=10,max_length=512)

class V28ConsentRequest(BaseModel):
    consent_type: str = Field(min_length=1,max_length=120)
    version: str = Field(min_length=1,max_length=120)

class V28ProjectRenameRequest(BaseModel):
    title: str = Field(min_length=1,max_length=120)

class V28ProjectDeleteRequest(BaseModel):
    reason: str = Field(default='user_request',max_length=200)


def is_sensitive_path(path: str) -> bool:
    basename = str(path).replace('\\', '/').rsplit('/', 1)[-1].lower()
    return (basename == '.env' or basename.startswith('.env.')
            or basename.startswith(('secrets.', 'credentials.'))
            or basename == 'config.json'
            or basename.endswith(('.pem', '.key', '.p12')))


_REPO_SECRET_VALUE_RE = re.compile(
    r'''(?i)(?P<prefix>["']?(?:api[_-]?key|token|secret|password)["']?\s*[:=]\s*)'''
    r'''(?P<value>"(?:\\.|[^"\\])*"?|'(?:\\.|[^'\\])*'?|[^\s,;}\]]+)'''
)


def _repo_summary_text(value: object) -> str:
    try:
        return value if isinstance(value, str) else str(value)
    except Exception:
        return ''


def _repo_summary(repo: dict[str,str]) -> dict:
    entries = [(_repo_summary_text(path), _repo_summary_text(value))
               for path, value in repo.items()]
    files = []
    for path, value in sorted(entries, key=lambda entry: entry[0]):
        file_summary = {'path': path, 'chars': len(value)}
        if not is_sensitive_path(path):
            preview = value[:400]

            def redact(match: re.Match) -> str:
                secret_value = match.group('value')
                quote = secret_value[0] if secret_value[:1] in ('"', "'") else ''
                closing_quote = quote if secret_value.endswith(quote) and len(secret_value) > 1 else ''
                masked_value = f'{quote}[REDACTED]{closing_quote}'
                return match.group('prefix') + masked_value

            file_summary['preview'] = _REPO_SECRET_VALUE_RE.sub(redact, preview)
        files.append(file_summary)
    return {'file_count': len(repo), 'total_chars': sum(len(value) for _, value in entries),
            'files': files}

@app.get('/',response_class=HTMLResponse)
def home()->str: return _HTML

@app.get('/api/status')
def status()->dict:
    # version is retained for V23 API-client compatibility; product_release is canonical.
    return {
        'product':'148AI','brand_domain':'148ailabs.com','tagline':'Build Anything.','version':'V23 Investor-Grade Prelaunch','product_release':'V24 International Readiness','current_release':'V25 Unified Core','universal_release':'V26 Universal Pro Reviewer Release','rights_release':'V27 Rights & Company OS','launch_candidate':'V28 148AI Launch Candidate',
        'default_cost_mode':'zero-cost/local-first','benchmark_catalog_cases':len(CASES),
        'supported_locales':list(SUPPORTED_LOCALES),
        'capabilities':['prompt-to-spec','autonomous repository generation','acceptance traceability','repair loop',
            'quality/security release gate','local-first multi-model routing','project memory/versioning','teams/RBAC',
            'credits/free-repair policy','integration registry','Android/iOS build contracts','Godot/Unity/Unreal build contracts',
            'PostgreSQL/Redis/S3 production adapters','release integrity/observability/recovery',
            'V10 behavior parity gate','V26 creator accounts/tenant isolation','multimodal creative asset planning','V27 rights/IP provenance and publish gate','one-founder company operating system','148AI plan economics/branding/provenance','generated-app auth/RBAC','hosted deployment isolation','authenticated realtime runtime'],
        'readiness':readiness_payload(),'international':international_payload(),'brand_readiness':brand_readiness(logo_pack_present=(_ASSET_DIR/'brand'/'148ai-logo-128.png').exists()).to_dict(),'launch_readiness':launch_readiness_payload(logo_pack_present=(_ASSET_DIR/'brand'/'148ai-logo-128.png').exists()),
    }

@app.get('/api/international/readiness')
def international_readiness()->dict: return international_payload()

@app.get('/api/integrations')
def integrations()->dict: return {'providers':integration_catalog()}

@app.get('/api/benchmark/catalog')
def benchmark_catalog(limit:int=20)->dict:
    n=max(1,min(limit,200))
    return {'total':len(CASES),'cases':[{'id':x.id,'category':x.category,'difficulty':x.difficulty,'prompt':x.prompt} for x in CASES[:n]]}

@app.get('/api/targets/mobile/{platform}')
def mobile_target(platform:str)->dict:
    try:return mobile_build_plan(platform).to_dict()
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc

@app.get('/api/targets/game/{engine}')
def game_target(engine:str)->dict:
    try:return engine_plan(engine).to_dict()
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc

@app.get('/api/source/mobile/{platform}')
def mobile_source(platform:str, app_name:str='Omni App')->dict:
    if platform.lower()=='android': repo=android_project(app_name=app_name)
    elif platform.lower()=='ios': repo=ios_project(app_name=app_name)
    else: raise HTTPException(400,'platform must be android or ios')
    return {'platform':platform.lower(),'repository':_repo_summary(repo)}

@app.get('/api/source/game/{engine}')
def game_source(engine:str, title:str='Omni Game')->dict:
    try: repo=game_project(engine,title=title)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    return {'engine':engine.lower(),'repository':_repo_summary(repo)}

@app.get('/api/agent-team')
def agent_team(target:str='web',mobile:bool=False,game:bool=False)->dict:
    return plan_team(target=target,has_ui=True,has_mobile=mobile,has_game=game).to_dict()

@app.post('/api/billing/classify')
def billing_classify(req:ChangeRequest,request:Request)->dict:
    _signed_in(request)
    d=classify_charge(category=req.category,estimated_compute_units=req.estimated_compute_units)
    return {'billable':d.billable,'credits':d.credits,'reason':d.reason.value}

@app.post('/api/demo/build')
def demo_build(req:PromptRequest)->dict:
    _reject_legacy_sync_build()  # directive §21: no deterministic shadow build in the durable deployment
    spec=demo_spec(req.prompt); repo=create_demo_repository(req.prompt,spec)
    report=StaticDemoVerifier().execute(repository=repo,spec=spec)
    quality=assess_repository(spec=spec,repository=repo,minimum_score=75)
    security=hostile_repository_scan(repo)
    tokens=derive_tokens(req.prompt)
    version=_workspace.commit(project_id=req.project_id,repository=repo,message='offline verified demo build')
    _memory.append(project_id=req.project_id,kind='user_intent',text=req.prompt,source_version=version.id)
    _memory.append(project_id=req.project_id,kind='quality',text=f'quality={quality.score} security_pass={security.passed}',source_version=version.id)
    return {
        'mode':'offline-deterministic-demo','status':'ready' if report.passed else 'failed',
        'truth_note':'This route proves product flow, quality/security gating and repository traceability without claiming arbitrary AI generation. /api/live/build requires a configured local model + Docker.',
        'spec':spec.to_dict(),'repository':_repo_summary(repo),
        'verification':{'passed':report.passed,'failures':[f.__dict__ for f in report.failures],'log':report.build_log},
        'quality':quality.to_dict(),'security':security.to_dict(),'design_system':tokens.to_dict(),
        'design_fingerprint':anti_template_fingerprint(tokens),'agent_team':plan_team(target='web').to_dict(),
        'version':{'id':version.id,'checksum':version.checksum},
    }

@app.get('/api/projects/{project_id}/history')
def project_history(project_id:str)->dict:
    _reject_demo_store()
    return {'project_id':project_id,'versions':[{'id':v.id,'parent_id':v.parent_id,'created_at':v.created_at,'message':v.message,'checksum':v.checksum,'file_count':len(v.files)} for v in _workspace.history(project_id)]}

@app.get('/api/projects/{project_id}/versions/{version_id}/download')
def download_version(project_id:str,version_id:str):
    _reject_demo_store()
    from .repository_assets import zip_bytes
    try: version=_workspace.get(project_id=project_id,version_id=version_id)
    except KeyError as exc: raise HTTPException(404,'version not found') from exc
    body=zip_bytes(dict(version.files),ordered=False)   # warehouse 118: images as files
    # X-Omni-Repository-SHA256 is the STORED repository's checksum (workspace._checksum: images as envelope text), the
    # value /history shows. The zip holds the decoded image bytes, so it is checked by X-Omni-Export-SHA256 (review
    # 2026-11-21: for a version with an image the first header does not describe the zip's files).
    headers={'Content-Disposition':f'attachment; filename="{project_id}-{version_id}.zip"','X-Omni-Repository-SHA256':version.checksum,
             'X-Omni-Export-SHA256':hashlib.sha256(body).hexdigest()}
    return StreamingResponse(io.BytesIO(body),media_type='application/zip',headers=headers)

@app.get('/api/projects/{project_id}/memory')
def project_memory(project_id:str)->dict:
    _reject_demo_store()
    return {'project_id':project_id,'context':_memory.context(project_id),'entries':[x.__dict__ for x in _memory.list(project_id)]}


def _verification_executor(gateway=None, *, game_stage=None):
    """The production verification chain. gateway=None leaves out the model
    review (used by the free replay of stored versions, gate_replay --verify).

    `game_stage` (a game build, omni_prod/game_kit/builder.py): a callable that takes the preview stage and returns the
    game_probe stage. A game goes through the SAME threshold (consistency, dependencies, sandbox build and verify), the same
    preview start and the same visual check as a site; game_probe plays the page in a real browser in place of the site's
    behavioural plan (an HTTP plan of a data model) and of its click-through of forms, neither of which describes a canvas game."""
    remote_url=os.getenv('OMNI_SANDBOX_RUNNER_URL','').strip()
    if remote_url:
        secret=os.getenv('OMNI_SANDBOX_SHARED_SECRET','')
        executor=RemoteSandboxRepositoryExecutor(RemoteSandboxConfig(remote_url,secret))
    else:
        if not shutil.which('docker'): raise RuntimeError('docker or OMNI_SANDBOX_RUNNER_URL is required for live generated-code execution')
        executor=SandboxRepositoryExecutor(limits=SandboxLimits())
    # Decision 2026-10-07 #25: only the image's pinned allowlist; anything else
    # fails as UNSUPPORTED_DEPENDENCY before the sandbox starts.
    # Directive 2026-10-10 P0.4/5/7: cross-file consistency (syntax, local
    # imports, routes, assets, manifest) read from the files before the sandbox.
    from .consistency_gate import ConsistencyGateExecutor
    executor=ConsistencyGateExecutor(executor,enabled=os.getenv('OMNI_CONSISTENCY_GATE','1')!='0')
    from .dependency_policy import DependencyGateExecutor
    executor=DependencyGateExecutor(executor)
    # Threshold = consistency + dependency gates + sandbox build/verify (short-circuits). The four checks below run
    # TOGETHER when it passed and report all failures at once (VerificationGroup, founder decision 2026-10-19).
    threshold=executor
    # The product must be startable for preview (contract + real start in the sandbox).
    from .preview_smoke import PreviewReadyExecutor
    preview=PreviewReadyExecutor(threshold)
    # Autonomous completion §1: the behavioural acceptance plan runs against
    # the started app inside the sandbox; a failure is repaired, not reported.
    from .behavior_acceptance import BehaviorAcceptanceExecutor
    behaviour=BehaviorAcceptanceExecutor(preview,enabled=os.getenv('OMNI_BEHAVIOR_ACCEPTANCE','1')!='0')
    # Directive 2026-10-09 §17: a real browser clicks through the product
    # (forms submitted twice, JS errors, feedback that disappears).
    from .browser_probe import BrowserFlowExecutor
    browser=BrowserFlowExecutor(behaviour,enabled=os.getenv('OMNI_BROWSER_CHECK','1')!='0')
    # Production Assurance v2 §6: desktop + mobile DOM audit and screenshots
    # (shadow mode until replay shows which rules may block).
    from .visual_qa import VisualQAExecutor
    visual=VisualQAExecutor(browser,enabled=os.getenv('OMNI_VISUAL_QA','1')!='0')
    stages=[preview,behaviour,browser,visual]
    from .feature_flags import SITE_AUTH_V2
    if SITE_AUTH_V2:
        # Work order 001 (flag site_auth_v2): the sign-in form at 320px / 140% zoom in a real browser.
        from .auth_form_check import AuthFormExecutor
        stages.append(AuthFormExecutor(visual))
    if game_stage is not None:
        # a game: game_probe takes the place of the behavioural plan, the form click-through and the sign-in form check (built
        # above, never run); the visual check follows it, so every stage reports together in the one group
        probe=game_stage(preview)
        visual=VisualQAExecutor(probe,enabled=os.getenv('OMNI_VISUAL_QA','1')!='0')
        visual.full_page_review=False       # OMNI_REVIEW_FULL_PAGE=on is the site's whole-page review: no browser runs of it on a game
        stages=[preview,probe,visual]
    # Agent OS §4/§10 (2026-10-08): QA Verifier with the web skills' checklists and static checks. Since 2026-10-19 it
    # is the LAST post-build check of the group (after the build it always runs; its findings go to the same repair).
    if gateway is not None:
        from .product_review import ProductReviewExecutor
        stages.append(ProductReviewExecutor(visual,gateway=gateway,max_reviews=int(os.getenv('OMNI_MAX_REVIEW_ROUNDS','2'))))
    from .verification_group import VerificationGroup
    executor=VerificationGroup(threshold,tuple(stages))
    # Quality shortfalls are repairable like failed checks (release gate uses
    # the same assess_repository and minimum).
    from .quality_gate import QualityAwareExecutor
    executor=QualityAwareExecutor(executor,minimum_score=int(os.getenv('OMNI_MIN_QUALITY_SCORE','80')))
    return executor

def _provider_health():
    """Wave A: durable provider circuit breakers (migration 036) shared by every
    build on this worker; None (per-gateway memory) without a database."""
    if _v28_pool is None:
        return None
    from .intelligence.health import HealthBook, PostgresHealthStore
    return HealthBook(PostgresHealthStore(_v28_pool))

def _model_gateway_and_executor():
    # M4: pure extraction out of _live_components() (behavior-preserving --
    # _live_components() below is unchanged in what it returns) so
    # _modification_components() can build the *same* gateway/sandbox-executor
    # wiring for its own, different set of agents (ChangeClassifierAgent /
    # RepairAgent / ProductEvolutionAgent) instead of duplicating this block.
    if os.getenv('OMNI_ENABLE_LIVE_BUILD')!='1': raise RuntimeError('OMNI_ENABLE_LIVE_BUILD=1 is required')
    gateway=_routed_gateway()
    executor=_verification_executor(gateway)
    return gateway,executor

def _routed_gateway(*, continuation_bound: int | None = None):
    """The model gateway of this process, under its ModelUsePolicy (zero-cost mode, external-fallback switch, budget, call
    count), and NOTHING else: no sandbox executor and no live-build switch. A paid live BUILD asks for the switch in
    _model_gateway_and_executor; a caller that needs one short model call (the logo's one-line translation, 30 tokens) takes
    only this, so it does not turn the API into a place that may start builds (the owner 2026-12-14).
    `continuation_bound`: how many further requests a cut answer may be continued with (None = the default of 8 in
    output_continuation); a caller with a fixed, tiny cost passes 0, so one call is exactly one provider request."""
    cfg=ModelRuntimeConfig.from_env(); fallback_cost=Decimal(os.getenv('OMNI_EXTERNAL_MAX_ESTIMATED_COST_USD_PER_CALL','0.25'))
    extra={}
    if continuation_bound is not None:
        from .model_gateway import OpenAICompatibleGateway
        def bounded(endpoint):
            client=OpenAICompatibleGateway(endpoint); client.continuation_bound=int(continuation_bound); return client
        extra['gateway_factory']=bounded
    return RoutedModelGateway(primary=ProviderRoute(cfg.primary,declared_quality=cfg.primary_quality) if cfg.primary is not None else None,fallback=tuple(ProviderRoute(ep,fallback_cost,declared_quality=(cfg.fallback_quality[i] if i<len(cfg.fallback_quality) else None)) for i,ep in enumerate(cfg.fallback)),ranked=cfg.catalog,routing_policy=cfg.routing,policy=cfg.policy,health=_provider_health(),**extra)

def _live_components():
    gateway,executor=_model_gateway_and_executor()
    # Attempt Ledger: each agent's calls carry its task type; each sandbox run is
    # recorded as a verification attempt on the same recorder as the gateway.
    from .attempt_ledger import RecordingExecutor, TaskTaggedGateway
    recorder=getattr(gateway,'recorder',None)
    if recorder is not None: executor=RecordingExecutor(executor,recorder)
    from .skill_selection import SkillContext
    from .feature_flags import skill_focus_on     # OMNI_SKILL_FOCUS (off by default): read once, here, so a mistyped value raises before any paid call
    skills=SkillContext(focus_on=skill_focus_on())     # one build's product kind, shared by its three prompt-writing agents (skill_selection)
    engine=AutonomousProductEngine(architect=ArchitectAgent(TaskTaggedGateway(gateway,'architecture'),skills),generator=GeneratorAgent(TaskTaggedGateway(gateway,'codegen'),skills),repairer=RepairAgent(TaskTaggedGateway(gateway,'repair'),skills),
        # CEO 2026-11-08: up to 6 repair rounds for a product build (was 3). The build's hard cost cap still stops
        # repairs once the budget is spent; OMNI_MAX_REPAIR_ROUNDS may lower it, never above REPAIR_ROUNDS_HARD_MAX.
        executor=executor,max_repair_rounds=int(os.getenv('OMNI_MAX_REPAIR_ROUNDS','6')),repair_ceiling=6)
    # CEO 2026-11-08 (bld_ca727ba7 stopped after 2 of 6 rounds): one second chance after a no-progress round.
    engine.no_progress_retries=max(0,min(2,int(os.getenv('OMNI_NO_PROGRESS_RETRIES','1') or 1)))
    engine.skill_context=skills
    return engine,gateway

def _live_engine()->AutonomousProductEngine:
    return _live_components()[0]

def _modification_components():
    # M4A/C: the same gateway + sandbox executor _live_components() uses, but
    # wired to the M4 agents CandidateModificationEngine needs instead of the
    # build agents. RepairAgent is reused verbatim (M4's own foundation
    # already established that: ModifierEngine.modify()'s free-repair path
    # and CandidateModificationEngine's do too, via run_free_repair()).
    # Returns (classifier, repairer, evolver, executor, gateway), matching
    # worker_tasks._run_modification_job()'s unpacking order.
    gateway,executor=_model_gateway_and_executor()
    from .attempt_ledger import RecordingExecutor, TaskTaggedGateway
    recorder=getattr(gateway,'recorder',None)
    if recorder is not None: executor=RecordingExecutor(executor,recorder)
    classifier=ChangeClassifierAgent(TaskTaggedGateway(gateway,'classification'))
    repairer=RepairAgent(TaskTaggedGateway(gateway,'repair'))
    evolver=ProductEvolutionAgent(TaskTaggedGateway(gateway,'modification'))
    return classifier,repairer,evolver,executor,gateway

@app.post('/api/live/build')
def live_build(req:PromptRequest)->dict:
    _reject_legacy_sync_build()
    try:
        engine,gateway=_live_components()
        context=_memory.context(req.project_id,max_chars=4000) if _memory.list(req.project_id) else ''
        effective=req.prompt if not context else req.prompt+'\n\nExisting project memory (preserve unless the new request conflicts):\n'+context
        result=engine.build(effective)
    except Exception as exc: raise HTTPException(status_code=503,detail=str(exc)[:1000]) from exc
    quality=assess_repository(spec=result.spec,repository=result.repository,minimum_score=int(os.getenv('OMNI_MIN_QUALITY_SCORE','80')))
    security=hostile_repository_scan(result.repository)
    reviews=[]
    if os.getenv('OMNI_ENABLE_SPECIALIST_REVIEW','1')=='1' and result.status=='ready':
        try:
            reviews=list(MultiAgentReviewTeam(gateway).review(spec=result.spec.to_dict(),repository_summary=_repo_summary(result.repository)))
        except Exception as exc:
            reviews=[]
            _memory.append(project_id=req.project_id,kind='review_warning',text='specialist review unavailable: '+str(exc)[:500])
    review_blocked=any(x.severity in {'blocker','high'} for x in reviews)
    version=_workspace.commit(project_id=req.project_id,repository=result.repository,message='live autonomous build')
    _memory.append(project_id=req.project_id,kind='user_intent',text=req.prompt,source_version=version.id)
    _memory.append(project_id=req.project_id,kind='build_result',text=f'status={result.status} quality={quality.score} security={security.passed} reviews={len(reviews)}',source_version=version.id)
    return {'mode':'live-autonomous','status':result.status,'release_ready':result.status=='ready' and quality.passed and security.passed and not review_blocked,
        'repair_rounds':result.repair_rounds,'spec':result.spec.to_dict(),'repository':_repo_summary(result.repository),
        'verification':{'passed':result.report.passed,'failures':[f.__dict__ for f in result.report.failures],'log':result.report.build_log[-4000:]},
        'quality':quality.to_dict(),'security':security.to_dict(),'specialist_reviews':[x.__dict__ for x in reviews],
        'version':{'id':version.id,'checksum':version.checksum}}




def _v26_bearer(request:Request)->str:
    # Bearer header (API clients) or the HttpOnly browser session cookie, with a
    # same-origin requirement for cookie-authenticated writes (CSRF guard).
    try:
        token, _transport = extract_session_token(request, allowed_origins=_ALLOWED_ORIGINS)
    except SessionTokenError as exc:
        raise HTTPException(exc.status_code, exc.detail) from exc
    return token

def _set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(value=token, **cookie_settings(production=_PRODUCTION))

def _clear_session_cookie(response: Response) -> None:
    settings = cookie_settings(production=_PRODUCTION)
    response.delete_cookie(settings['key'], path=settings['path'], secure=settings['secure'],
                           httponly=True, samesite=settings['samesite'])

def _signed_in(request: Request, platform=None):
    """S4.5 (2026-11-26): a route that is not public checks the caller's session itself -- the cookie the web app sends,
    or a Bearer token -- against the account store of its generation (v28 unless one is given). production_auth runs
    only with OMNI_ENV=production, which Vercel production does not set, and it accepts a Bearer token only while the
    web app signs in with the cookie: no route may rely on it."""
    try:
        return (platform or _v28).account(_v26_bearer(request))
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc

def _reject_demo_store() -> None:
    """S4.5 (2026-11-26): the in-process demo store (_workspace, _memory, _unified) is written only by the demo, live and
    v25 builds, which a durable deployment refuses; there its readers are refused too, for every caller, instead of
    answering anyone -- signed in or not -- from a store that never holds a customer project."""
    if _legacy_refused():
        raise HTTPException(410, {'error': 'legacy_path_disabled',
                                  'message': 'This legacy demo path is not part of the verified pipeline and is disabled here.'})

@app.post('/api/v26/auth/register')
def v26_register(req:V26AuthRequest)->dict:
    try: return _v26.register(email=req.email,password=req.password)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc

@app.post('/api/v26/auth/login')
def v26_login(req:V26AuthRequest)->dict:
    try: return _v26.login(email=req.email,password=req.password)
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc

@app.get('/api/v26/me')
def v26_me(request:Request)->dict:
    try: a=_v26.account(_v26_bearer(request))
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc
    return {'id':a.id,'email':a.email,'created_at':a.created_at}

@app.post('/api/v26/projects')
def v26_create_project(req:V26ProjectCreateRequest,request:Request)->dict:
    try:return _v26.create_project(token=_v26_bearer(request),title=req.title)
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc

@app.get('/api/v26/projects')
def v26_projects(request:Request)->dict:
    try:return {'projects':_v26.list_projects(token=_v26_bearer(request))}
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc

@app.post('/api/v26/projects/{project_id}/build')
def v26_build(project_id:str,req:V26BuildRequest,request:Request)->dict:
    _reject_legacy_sync_build()  # directive §21: no deterministic shadow build in the durable deployment
    try:return _v26.build(token=_v26_bearer(request),project_id=project_id,prompt=req.prompt)
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc

@app.get('/api/v26/projects/{project_id}/history')
def v26_history(project_id:str,request:Request)->dict:
    try:return {'project_id':project_id,'versions':_v26.history(token=_v26_bearer(request),project_id=project_id)}
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc

@app.post('/api/v26/projects/{project_id}/patch')
def v26_patch(project_id:str,req:V25PatchRequest,request:Request)->dict:
    try:return _v26.patch(token=_v26_bearer(request),project_id=project_id,payload={'files':req.files},message=req.message)
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc
    except (KeyError,ValueError) as exc: raise HTTPException(400,str(exc)) from exc

@app.post('/api/v26/projects/{project_id}/restore')
def v26_restore(project_id:str,req:V26RestoreRequest,request:Request)->dict:
    try:return _v26.restore(token=_v26_bearer(request),project_id=project_id,version_id=req.version_id)
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc
    except KeyError as exc: raise HTTPException(404,'version not found') from exc

@app.get('/api/v26/projects/{project_id}/export')
def v26_export(project_id:str,request:Request,version_id:str|None=None):
    try:payload=_v26.export(token=_v26_bearer(request),project_id=project_id,version_id=version_id)
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc
    except KeyError as exc: raise HTTPException(404,'project/version not found') from exc
    return Response(payload,media_type='application/zip',headers={'Content-Disposition':f'attachment; filename="{project_id}.zip"'})

@app.post('/api/v26/projects/{project_id}/promote')
def v26_promote(project_id:str,request:Request,version_id:str|None=None)->dict:
    _reject_unbacked_publish()
    try:return _v26.promote(token=_v26_bearer(request),project_id=project_id,version_id=version_id)
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc
    except KeyError as exc: raise HTTPException(404,'project/version not found') from exc

@app.post('/api/v26/brain/plan')
def v26_brain_plan(req:V26BuildRequest,request:Request)->dict:
    try:_v26.account(_v26_bearer(request))
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc
    return OmniUniversalBrain().decide(req.prompt).to_dict()


@app.post('/api/v26/projects/{project_id}/live-build')
def v26_live_build(project_id:str,req:V26BuildRequest,request:Request)->dict:
    _reject_legacy_sync_build()
    token=_v26_bearer(request)
    try:
        account,key=_v26.resolve_project_key(token=token,project_id=project_id)
        decision=_v26.brain.decide(req.prompt)
        engine,gateway=_live_components()
        result=engine.build(req.prompt)
        quality=assess_repository(spec=result.spec,repository=result.repository,minimum_score=int(os.getenv('OMNI_MIN_QUALITY_SCORE','80')))
        security=hostile_repository_scan(result.repository)
        repo=dict(result.repository); repo.update(_v26.brain.creative.repository_files(decision.creative))
        version=_v26.engine.workspace.commit(project_id=key,repository=repo,message='V26 live autonomous build')
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc
    except Exception as exc: raise HTTPException(503,str(exc)[:1000]) from exc
    return {'mode':'v26-live-autonomous','status':result.status,'release_ready':result.status=='ready' and quality.passed and security.passed,
            'project_id':project_id,'owner_id':account.id,'version_id':version.id,'checksum':version.checksum,'file_count':len(repo),
            'repair_rounds':result.repair_rounds,'brain':decision.to_dict(),'quality':quality.to_dict(),'security':security.to_dict(),
            'truth':'This route uses a configured local/self-hosted model and sandbox. If those services are absent it fails closed with 503.'}

@app.get('/api/v26/capabilities')
def v26_capabilities(request:Request)->dict:
    _signed_in(request, _v26)
    return {'release':'V26 Universal Pro','creator_security':['signup/login','PBKDF2 password hashing','signed session tokens','owner-scoped project IDs','cross-user denial'],
            'creation':['web','android-source','ios-source','godot','unity','unreal','repository versioning','patch/restore/export/deploy'],
            'creative':['image','icon','audio','music','voice','video','3D model','PBR texture'],
            'brain':['local-first model router','specialist agents','deterministic coverage planner','acceptance/quality/security gates'],
            'truth':'Media kinds are planned contracts until a real configured provider materializes files.'}

@app.get('/hosted/v26/{deployment_id}',response_class=HTMLResponse)
def v26_hosted_page(deployment_id:str)->str:
    try:
        snap=_v26.engine.deployment(deployment_id); repo=_v26.engine.deployed_repository(deployment_id)
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    return repo.get('index.html',f'<h1>{snap.project_id}</h1>')

@app.post('/runtime/v26/{deployment_id}/register')
def v26_runtime_register(deployment_id:str,req:RuntimeRegisterRequest)->dict:
    try: role,issued=_v26.engine.runtime(deployment_id).register(email=req.email,credential=req.password)
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    return {'role':role,'token':issued}

@app.post('/runtime/v26/{deployment_id}/login')
def v26_runtime_login(deployment_id:str,req:RuntimeLoginRequest)->dict:
    try: role,issued=_v26.engine.runtime(deployment_id).login(email=req.email,credential=req.password)
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc
    return {'role':role,'token':issued}

@app.get('/runtime/v26/{deployment_id}/data/{collection}')
def v26_runtime_list(deployment_id:str,collection:str,request:Request)->dict:
    token=_runtime_bearer(request)
    try:return {'items':_v26.engine.runtime(deployment_id).list(token=token,collection=collection)}
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc

@app.post('/runtime/v26/{deployment_id}/data/{collection}')
def v26_runtime_create(deployment_id:str,collection:str,req:RuntimeDataRequest,request:Request)->dict:
    token=_runtime_bearer(request)
    try:return _v26.engine.runtime(deployment_id).create(token=token,collection=collection,payload=req.payload)
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc

@app.websocket('/runtime/v26/{deployment_id}/ws')
async def v26_runtime_ws(websocket:WebSocket,deployment_id:str,token:str=''):
    try:claims=_v26.engine.runtime(deployment_id).websocket_authorize(token)
    except Exception:
        await websocket.close(code=4401); return
    await websocket.accept(); await websocket.send_json({'authenticated':True,'role':claims.role,'deployment_id':deployment_id})
    try:
        while True:
            payload=await websocket.receive_json(); await websocket.send_json({'echo':payload,'deployment_id':deployment_id})
    except WebSocketDisconnect:return


@app.get('/api/v25/parity')
def v25_parity(request:Request)->dict:
    _signed_in(request)
    return {
        'baseline':'Omni Creator V10 validation behavior',
        'release':'V25 Unified Core',
        'gates':['generated-app-auth-rbac','hosted-deployment-isolation','authenticated-websocket',
                 'maps-realtime-payments-planning','android-studio-source','godot-4-3d-source',
                 'safe-repository-patching','omni-android-aab-ci','version-isolation'],
    }

@app.post('/api/v25/build')
def v25_build(req:PromptRequest)->dict:
    _reject_legacy_sync_build()  # directive §21: no deterministic shadow build in the durable deployment
    result=_unified.build(project_id=req.project_id,prompt=req.prompt)
    return result.to_dict()

@app.get('/api/v25/projects/{project_id}/export')
def v25_export(project_id:str,version_id:str|None=None):
    _reject_demo_store()
    try: payload=_unified.export_zip(project_id=project_id,version_id=version_id)
    except KeyError as exc: raise HTTPException(404,'project/version not found') from exc
    return Response(payload,media_type='application/zip',headers={'Content-Disposition':f'attachment; filename="{project_id}.zip"'})

@app.post('/api/v25/projects/{project_id}/patch')
def v25_patch(project_id:str,req:V25PatchRequest)->dict:
    try: version=_unified.patch(project_id=project_id,payload={'files':req.files},message=req.message)
    except KeyError as exc: raise HTTPException(404,'project not found') from exc
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    return {'project_id':project_id,'version_id':version.id,'parent_id':version.parent_id,'checksum':version.checksum}

@app.post('/api/v25/projects/{project_id}/promote')
def v25_promote(project_id:str,version_id:str|None=None)->dict:
    _reject_unbacked_publish()
    try: snap=_unified.promote(project_id=project_id,version_id=version_id)
    except KeyError as exc: raise HTTPException(404,'project/version not found') from exc
    return snap.__dict__

@app.get('/api/v25/source/omni-android')
def v25_omni_android()->dict:
    repo=omni_android_release_project()
    return {'status':'SOURCE_READY','repository':_repo_summary(repo)}

@app.get('/hosted/v25/{deployment_id}',response_class=HTMLResponse)
def v25_hosted_page(deployment_id:str)->str:
    try:
        snap=_unified.deployment(deployment_id)
        repo=_unified.deployed_repository(deployment_id)
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    return repo.get('index.html',f'<h1>{snap.project_id}</h1>')


def _runtime_bearer(request:Request)->str:
    raw=request.headers.get('authorization','')
    if not raw.startswith('Bearer '): raise HTTPException(401,'authentication required')
    return raw[7:]

@app.post('/runtime/v25/{deployment_id}/register')
def v25_runtime_register(deployment_id:str,req:RuntimeRegisterRequest)->dict:
    try: role,issued=_unified.runtime(deployment_id).register(email=req.email,credential=req.password)
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    return {'role':role,'token':issued}

@app.post('/runtime/v25/{deployment_id}/login')
def v25_runtime_login(deployment_id:str,req:RuntimeLoginRequest)->dict:
    try: role,issued=_unified.runtime(deployment_id).login(email=req.email,credential=req.password)
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc
    return {'role':role,'token':issued}

@app.get('/runtime/v25/{deployment_id}/data/{collection}')
def v25_runtime_list(deployment_id:str,collection:str,request:Request)->dict:
    token=_runtime_bearer(request)
    try: items=_unified.runtime(deployment_id).list(token=token,collection=collection)
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc
    return {'items':items}

@app.post('/runtime/v25/{deployment_id}/data/{collection}')
def v25_runtime_create(deployment_id:str,collection:str,req:RuntimeDataRequest,request:Request)->dict:
    token=_runtime_bearer(request)
    try: return _unified.runtime(deployment_id).create(token=token,collection=collection,payload=req.payload)
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc

@app.websocket('/runtime/v25/{deployment_id}/ws')
async def v25_runtime_ws(websocket:WebSocket,deployment_id:str,token:str=''):
    try: claims=_unified.runtime(deployment_id).websocket_authorize(token)
    except Exception:
        await websocket.close(code=4401); return
    await websocket.accept()
    await websocket.send_json({'authenticated':True,'role':claims.role,'deployment_id':deployment_id})
    try:
        while True:
            payload=await websocket.receive_json()
            await websocket.send_json({'echo':payload,'deployment_id':deployment_id})
    except WebSocketDisconnect:
        return

_ASSET_DIR=Path(__file__).resolve().parent/'assets'
# Cache busting (2026-10-28): every deploy references its own asset version, and the assets revalidate, so a fixed
# app.js reaches a browser that had the old one cached. An already-open tab keeps its old JS until reloaded; the API
# stays compatible with it (e.g. the old approve_spec on the conversation route is routed to the approval action).
_ASSET_VERSION=hashlib.sha256(b''.join((_ASSET_DIR/n).read_bytes() for n in ('app.js','visual-edit.js','app.css'))).hexdigest()[:12]
_HTML=(_ASSET_DIR/'index.html').read_text(encoding='utf-8')
for _n in ('app.js','visual-edit.js','app.css'):
    _HTML=_HTML.replace(f'/assets/{_n}"', f'/assets/{_n}?v={_ASSET_VERSION}"')
_REVALIDATE={'Cache-Control':'no-cache'}

# WH-100: the page references each asset as /assets/<name>?v=<hash of the three files>, so a request that carries the
# current hash can never be stale: it is served immutable and the CDN/browser stop calling the Python function (and its
# cold start) for every asset on every page load. A request without the hash, or with an old one, keeps no-cache.
_IMMUTABLE={'Cache-Control':'public, max-age=31536000, immutable'}

def _asset_cache_headers(request:Request)->dict:
    return _IMMUTABLE if request.query_params.get('v')==_ASSET_VERSION else _REVALIDATE

@app.get('/assets/app.css')
def asset_css(request:Request): return Response((_ASSET_DIR/'app.css').read_text(encoding='utf-8'),media_type='text/css',headers=_asset_cache_headers(request))

@app.get('/assets/app.js')
def asset_js(request:Request): return Response((_ASSET_DIR/'app.js').read_text(encoding='utf-8'),media_type='application/javascript',headers=_asset_cache_headers(request))

@app.get('/assets/visual-edit.js')
def asset_visual_edit_js(request:Request): return Response((_ASSET_DIR/'visual-edit.js').read_text(encoding='utf-8'),media_type='application/javascript',headers=_asset_cache_headers(request))

@app.get('/manifest.webmanifest')
def pwa_manifest(): return Response((_ASSET_DIR/'manifest.webmanifest').read_text(encoding='utf-8'),media_type='application/manifest+json',headers={'Cache-Control':'public,max-age=3600'})

@app.get('/sw.js')
def service_worker(): return Response((_ASSET_DIR/'sw.js').read_text(encoding='utf-8'),media_type='application/javascript',headers={'Cache-Control':'no-cache','Service-Worker-Allowed':'/'})

# ---- V27 Rights/IP + one-founder Company OS ---------------------------------
def _v27_bearer(request:Request)->str:
    return _v26_bearer(request)

@app.post('/api/v27/auth/register')
def v27_register(req:V26AuthRequest)->dict:
    try: return _v27.register(email=req.email,password=req.password)
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc

@app.post('/api/v27/auth/login')
def v27_login(req:V26AuthRequest)->dict:
    try: return _v27.login(email=req.email,password=req.password)
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc

@app.get('/api/v27/me')
def v27_me(request:Request)->dict:
    try: a=_v27.account(_v27_bearer(request))
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc
    return {'id':a.id,'email':a.email,'created_at':a.created_at}

@app.post('/api/v27/projects')
def v27_create_project(req:V26ProjectCreateRequest,request:Request)->dict:
    try:return _v27.create_project(token=_v27_bearer(request),title=req.title)
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc

@app.get('/api/v27/projects')
def v27_projects(request:Request)->dict:
    try:return {'projects':_v27.list_projects(token=_v27_bearer(request))}
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc

@app.post('/api/v27/projects/{project_id}/build')
def v27_build(project_id:str,req:V27BuildRequest,request:Request)->dict:
    _reject_legacy_sync_build()  # directive §21: no deterministic shadow build in the durable deployment
    try:return _v27.build(token=_v27_bearer(request),project_id=project_id,prompt=req.prompt,target_markets=tuple(req.target_markets))
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc

@app.get('/api/v27/projects/{project_id}/history')
def v27_history(project_id:str,request:Request)->dict:
    try:return {'project_id':project_id,'versions':_v27.history(token=_v27_bearer(request),project_id=project_id)}
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc

@app.post('/api/v27/projects/{project_id}/patch')
def v27_patch(project_id:str,req:V25PatchRequest,request:Request)->dict:
    try:return _v27.patch(token=_v27_bearer(request),project_id=project_id,payload={'files':req.files},message=req.message)
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc
    except (KeyError,ValueError) as exc: raise HTTPException(400,str(exc)) from exc

@app.post('/api/v27/projects/{project_id}/restore')
def v27_restore(project_id:str,req:V26RestoreRequest,request:Request)->dict:
    try:return _v27.restore(token=_v27_bearer(request),project_id=project_id,version_id=req.version_id)
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc
    except KeyError as exc: raise HTTPException(404,'version not found') from exc

@app.get('/api/v27/projects/{project_id}/export')
def v27_export(project_id:str,request:Request,version_id:str|None=None):
    try:payload=_v27.export(token=_v27_bearer(request),project_id=project_id,version_id=version_id)
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc
    except KeyError as exc: raise HTTPException(404,'project/version not found') from exc
    return Response(payload,media_type='application/zip',headers={'Content-Disposition':f'attachment; filename="{project_id}.zip"'})

@app.get('/api/v27/projects/{project_id}/rights')
def v27_rights(project_id:str,request:Request)->dict:
    try:return _v27.rights_status(token=_v27_bearer(request),project_id=project_id)
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc

@app.post('/api/v27/projects/{project_id}/rights/evidence')
def v27_rights_evidence(project_id:str,req:V27RightsEvidenceRequest,request:Request)->dict:
    try:
        return _v27.add_rights_evidence(
            token=_v27_bearer(request),project_id=project_id,right_kind=req.right_kind,
            subject=req.subject,evidence_type=req.evidence_type,scope=req.scope,
            source_reference=req.source_reference,verified=False,
        )
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc

@app.post('/api/v27/projects/{project_id}/rights/review')
def v27_rights_review(project_id:str,req:V27RightsReviewRequest,request:Request)->dict:
    expected=os.getenv('OMNI_RIGHTS_REVIEW_KEY','')
    provided=request.headers.get('x-omni-rights-review-key','')
    if not expected or not provided or not hmac.compare_digest(expected,provided):
        raise HTTPException(403,'rights reviewer authorization required')
    try:return _v27.verify_rights_evidence(token=_v27_bearer(request),project_id=project_id,evidence_id=req.evidence_id)
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc
    except KeyError as exc: raise HTTPException(404,'rights evidence not found') from exc

@app.post('/api/v27/projects/{project_id}/rights/original-alternative')
def v27_original_alternative(project_id:str,req:V27OriginalizeRequest,request:Request)->dict:
    try:return _v27.original_alternative(token=_v27_bearer(request),project_id=project_id,prompt=req.prompt)
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc

@app.post('/api/v27/projects/{project_id}/promote')
def v27_promote(project_id:str,request:Request,version_id:str|None=None)->dict:
    _reject_unbacked_publish()
    try:return _v27.promote(token=_v27_bearer(request),project_id=project_id,version_id=version_id)
    except PermissionError as exc: raise HTTPException(409,str(exc)) from exc
    except KeyError as exc: raise HTTPException(404,'project/version not found') from exc

@app.post('/api/v27/brain/plan')
def v27_brain_plan(req:V27BuildRequest,request:Request)->dict:
    try:_v27.account(_v27_bearer(request))
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc
    return _v27.brain.decide(req.prompt,target_markets=tuple(req.target_markets)).to_dict()

@app.get('/api/v27/rights/jurisdictions')
def v27_jurisdictions(request:Request)->dict:
    _signed_in(request, _v27)
    return {'profiles':{k:v.to_dict() for k,v in JURISDICTIONS.items()},'truth':'Profiles are a maintained risk-policy baseline, not exhaustive legal advice.'}

@app.get('/api/v27/company-os')
def v27_company_os(request:Request)->dict:
    _signed_in(request, _v27)
    return _v27.company_operating_system()

@app.get('/api/v27/company-os/departments/{department_id}')
def v27_company_department(department_id:str,request:Request)->dict:
    _signed_in(request, _v27)
    try:return _v27.company_os.department(department_id)
    except KeyError as exc: raise HTTPException(404,'department not found') from exc

@app.post('/api/v27/company-os/triage')
def v27_company_triage(req:V27CompanyTriageRequest,request:Request)->dict:
    _signed_in(request, _v27)
    return {'tasks':_v27.company_os.triage([x.model_dump() for x in req.signals])}

@app.post('/api/v27/company-os/ceo-brief')
def v27_company_ceo_brief(req:V27CEOBriefRequest,request:Request)->dict:
    _signed_in(request, _v27)
    return _v27.company_os.ceo_brief(signals=[x.model_dump() for x in req.signals],metrics=req.metrics,max_priorities=req.max_priorities)

@app.post('/api/v27/company-os/release-council/evaluate')
def v27_release_council_evaluate(req:V27ReleaseCouncilRequest,request:Request)->dict:
    _signed_in(request, _v27)
    return _v27.company_os.evaluate_release(req.gates,founder_public_launch_approved=req.founder_public_launch_approved)

@app.post('/api/v27/projects/{project_id}/live-build')
def v27_live_build(project_id:str,req:V27BuildRequest,request:Request)->dict:
    _reject_legacy_sync_build()
    token=_v27_bearer(request)
    try:
        account,key=_v27.resolve_project_key(token=token,project_id=project_id)
        decision=_v27.brain.decide(req.prompt,target_markets=tuple(req.target_markets))
        evidence=_v27._evidence_for(key)
        assessment=_v27.rights.assess(req.prompt,target_markets=tuple(req.target_markets),evidence=evidence,
            synthetic_person_media=bool(decision.rights.required_disclosures))
        engine,gateway=_live_components()
        result=engine.build(req.prompt)
        quality=assess_repository(spec=result.spec,repository=result.repository,minimum_score=int(os.getenv('OMNI_MIN_QUALITY_SCORE','80')))
        security=hostile_repository_scan(result.repository)
        repo=dict(result.repository)
        repo.update(_v27.brain.creative.repository_files(decision.creative))
        repo.update(_v27.rights.repository_files(assessment,original_prompt=req.prompt))
        version=_v27.engine.workspace.commit(project_id=key,repository=repo,message='V27 live autonomous build + rights manifest')
        _v27._rights_assessment[key]=assessment; _v27._rights_prompt[key]=req.prompt; _v27._rights_markets[key]=tuple(req.target_markets)
    except PermissionError as exc: raise HTTPException(403,str(exc)) from exc
    except Exception as exc: raise HTTPException(503,str(exc)[:1000]) from exc
    return {'mode':'v27-live-autonomous','status':result.status,
            'release_ready':result.status=='ready' and quality.passed and security.passed and assessment.publish_allowed,
            'project_id':project_id,'owner_id':account.id,'version_id':version.id,'checksum':version.checksum,'file_count':len(repo),
            'repair_rounds':result.repair_rounds,'brain':decision.to_dict(),'rights':assessment.to_dict(),
            'quality':quality.to_dict(),'security':security.to_dict(),
            'truth':'Live generation requires configured local/self-hosted model + sandbox and fails closed when absent. Rights gate remains independent of model output.'}

@app.get('/hosted/v27/{deployment_id}',response_class=HTMLResponse)
def v27_hosted_page(deployment_id:str)->str:
    try:
        snap=_v27.engine.deployment(deployment_id); repo=_v27.engine.deployed_repository(deployment_id)
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    return repo.get('index.html',f'<h1>{snap.project_id}</h1>')

@app.post('/runtime/v27/{deployment_id}/register')
def v27_runtime_register(deployment_id:str,req:RuntimeRegisterRequest)->dict:
    try: role,issued=_v27.engine.runtime(deployment_id).register(email=req.email,credential=req.password)
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    except ValueError as exc: raise HTTPException(400,str(exc)) from exc
    return {'role':role,'token':issued}

@app.post('/runtime/v27/{deployment_id}/login')
def v27_runtime_login(deployment_id:str,req:RuntimeLoginRequest)->dict:
    try: role,issued=_v27.engine.runtime(deployment_id).login(email=req.email,credential=req.password)
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc
    return {'role':role,'token':issued}

@app.get('/runtime/v27/{deployment_id}/data/{collection}')
def v27_runtime_list(deployment_id:str,collection:str,request:Request)->dict:
    token=_runtime_bearer(request)
    try:return {'items':_v27.engine.runtime(deployment_id).list(token=token,collection=collection)}
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc

@app.post('/runtime/v27/{deployment_id}/data/{collection}')
def v27_runtime_create(deployment_id:str,collection:str,req:RuntimeDataRequest,request:Request)->dict:
    token=_runtime_bearer(request)
    try:return _v27.engine.runtime(deployment_id).create(token=token,collection=collection,payload=req.payload)
    except KeyError as exc: raise HTTPException(404,'deployment not found') from exc
    except PermissionError as exc: raise HTTPException(401,str(exc)) from exc

@app.websocket('/runtime/v27/{deployment_id}/ws')
async def v27_runtime_ws(websocket:WebSocket,deployment_id:str,token:str=''):
    try:claims=_v27.engine.runtime(deployment_id).websocket_authorize(token)
    except Exception:
        await websocket.close(code=4401); return
    await websocket.accept(); await websocket.send_json({'authenticated':True,'role':claims.role,'deployment_id':deployment_id})
    try:
        while True:
            payload=await websocket.receive_json(); await websocket.send_json({'echo':payload,'deployment_id':deployment_id})
    except WebSocketDisconnect:return

# ---- V28 148AI brand, plan economics, integrations -------------------------
@app.get('/api/v28/brand/readiness')
def v28_brand_readiness() -> dict:
    return brand_readiness(logo_pack_present=(_ASSET_DIR/'brand'/'148ai-logo-128.png').exists()).to_dict()

@app.get('/api/v28/launch/readiness')
def v28_launch_readiness() -> dict:
    return launch_readiness_payload(logo_pack_present=(_ASSET_DIR/'brand'/'148ai-logo-128.png').exists())

@app.get('/api/v28/source/client/{platform}')
def v28_brand_client_source(platform: str) -> dict:
    p=platform.lower()
    if p=='android': repo=android_client()
    elif p=='ios': repo=ios_client()
    else: raise HTTPException(400,'platform must be android or ios')
    return {'brand':'148AI','platform':p,'repository':_repo_summary(repo),'truth':'Source-ready only. Signed store binaries require external signing credentials.'}

@app.get('/api/v28/ui/translations')
def v28_ui_translations() -> dict:
    return ui_translation_payload()

def _v28_bearer(request: Request) -> str:
    return _v26_bearer(request)

def _m5_identity_service():
    identity = getattr(getattr(_v28, 'accounts', None), 'identity', None)
    if identity is None:
        raise HTTPException(503, 'durable identity lifecycle requires PostgreSQL creator persistence')
    return identity

@app.get('/api/v28/pricing')
def v28_pricing() -> dict:
    return _v28.pricing()

@app.post('/api/v28/billing/checkout')
def v28_billing_checkout(req: V28CheckoutRequest, request: Request) -> dict:
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        session = StripeCheckoutClient().create_subscription(user_id=account.id, email=account.email, plan=req.plan)
        return {'checkout_session_id': session.id, 'url': session.url, 'plan': session.plan, 'provider': 'stripe'}
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except (PermissionError, StripeBillingError) as exc:
        code = 401 if isinstance(exc, PermissionError) else 503
        raise HTTPException(code, str(exc)) from exc

@app.post('/api/v28/billing/stripe/webhook')
async def v28_stripe_webhook(request: Request) -> dict:
    payload = await request.body()
    signature = request.headers.get('stripe-signature', '')
    secret = os.getenv('STRIPE_WEBHOOK_SECRET', '').strip()
    try:
        event = verify_stripe_signature(payload, signature, secret)
        return _stripe_webhooks_v28.process(event)
    except StripeBillingError as exc:
        raise HTTPException(400, str(exc)) from exc

@app.post('/api/v28/auth/register')
def v28_register(req: V26AuthRequest, response: Response) -> dict:
    if req.display_name is not None:
        try:                                       # a bad name is refused BEFORE the account is made
            validate_profile(display_name=req.display_name, preferred_lang=None, business_name=None)
        except ProfileError as exc:
            raise HTTPException(422, str(exc)) from exc
    try:
        payload = _v28.register(email=req.email, password=req.password)
        new_account = True
    except ValueError as exc:
        if 'already exists' not in str(exc).lower():
            raise HTTPException(400, str(exc)) from exc
        try:
            payload = _v28.login(email=req.email, password=req.password)
        except PermissionError:
            raise HTTPException(409, 'account already exists') from exc
        payload['existing_account'] = True
        new_account = False
    if new_account and req.display_name is not None:
        # Only a NEW account takes the name from this call: signing in through "register" never renames an account.
        # If this write fails the account exists without a name (the error is not hidden; signing in asks for the name once).
        try:
            _profiles.save(payload['user']['id'], display_name=req.display_name)
        except ProfileNotReady as exc:
            # Migration 054 pending: the account exists and signs in; the name is NOT stored, and the answer says so
            # (profile_ready false below; the screen asks for the name once the migration is applied).
            logging.getLogger(__name__).error('sign-up name not stored: %s', exc)
    _set_session_cookie(response, payload['token'])
    if 'subscription' not in payload:
        payload['subscription'] = _v28.subscription(token=payload['token'])
    payload.update(_profiles.me_fields(payload['user']['id']))
    return payload

@app.post('/api/v28/auth/login')
def v28_login(req: V26AuthRequest, response: Response) -> dict:
    try:
        payload = _v28.login(email=req.email, password=req.password)
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    # A subscription failure must not look like a wrong password.
    payload['subscription'] = _v28.subscription(token=payload['token'])
    _set_session_cookie(response, payload['token'])
    return payload

@app.post('/api/v28/auth/logout')
def v28_logout(request: Request, response: Response) -> dict:
    # The browser cookie is always cleared, even if server-side revocation is
    # unavailable (memory mode) or the session already expired.
    # Raising would discard the Set-Cookie header, so failures are reported in
    # the body: the browser is signed out either way, and the response says
    # truthfully whether the server-side session was revoked.
    _clear_session_cookie(response)
    try:
        _m5_identity_service().logout(_v28_bearer(request))
        return {'logged_out': True, 'server_session_revoked': True}
    except HTTPException as exc:
        return {'logged_out': True, 'server_session_revoked': False, 'reason': str(exc.detail)}
    except PermissionError as exc:
        return {'logged_out': True, 'server_session_revoked': False, 'reason': str(exc)}

@app.get('/api/v28/auth/sessions')
def v28_sessions(request: Request) -> dict:
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        return {'sessions': [x.to_dict() for x in _m5_identity_service().list_sessions(account.id)]}
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc

@app.post('/api/v28/auth/sessions/{session_id}/revoke')
def v28_revoke_session(session_id: str, request: Request) -> dict:
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        _m5_identity_service().revoke_session(account.id, session_id)
        return {'revoked': True, 'session_id': session_id}
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc

@app.post('/api/v28/auth/email-verification/request', status_code=202)
def v28_request_email_verification(request: Request) -> dict:
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        _m5_identity_service().request_email_verification(account.id)
        return {'accepted': True}
    except HTTPException:
        raise                  # S4.5: a missing session is 401 (it was caught below and said as 400 "401: ...")
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc

@app.post('/api/v28/auth/verify-email')
def v28_verify_email(req: V28VerifyEmailRequest) -> dict:
    try:
        state = _m5_identity_service().verify_email(req.token)
        return {'verified': True, 'user_id': state.id}
    except Exception as exc:
        raise HTTPException(400, str(exc)) from exc

@app.post('/api/v28/auth/password-reset/request', status_code=202)
@answers_no_sooner_than(RESET_ANSWER_SECONDS)   # 2026-11-26: a token row is written for a known e-mail only; same time
def v28_request_password_reset(req: V28PasswordResetRequest) -> dict:
    # Enumeration-safe and secret-safe: raw reset token is intentionally discarded
    # here. A configured outbound email adapter may consume it internally later.
    _m5_identity_service().request_password_reset(req.email)
    return {'accepted': True}

@app.post('/api/v28/auth/password-reset/confirm')
def v28_confirm_password_reset(req: V28PasswordResetConfirmRequest) -> dict:
    try:
        _m5_identity_service().reset_password(req.token, req.new_password)
        return {'reset': True}
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from exc

@app.post('/api/v28/auth/consents')
def v28_record_consent(req: V28ConsentRequest, request: Request) -> dict:
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        record = _m5_identity_service().record_consent(account.id, consent_type=req.consent_type, version=req.version)
        return {'consent_type': record.consent_type, 'version': record.version, 'accepted_at': record.accepted_at}
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc

@app.post('/api/v28/auth/data-export', status_code=202)
def v28_request_data_export(request: Request) -> dict:
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        record = _m5_identity_service().request_data_export(account.id)
        return {'request_id': record.request_id, 'status': record.status}
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc

@app.post('/api/v28/auth/account-deletion', status_code=202)
def v28_request_account_deletion(request: Request) -> dict:
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        record = _m5_identity_service().request_account_deletion(account.id)
        return {'request_id': record.request_id, 'status': record.status}
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc

_ME_ROLLOUT_LOGGED: set = set()


def _me_outputs(account_id: str) -> dict:
    """What the welcome may offer THIS account (the owner, 2026-11-30): the output types the engine builds for it
    (output_profile.executable_for: EXECUTABLE less each rollout-gated family the rollout does not give the account) and
    the page types of the website profile. The client derives its suggestion chips from this and from nothing else, so a
    game is offered only to an account the games rollout admits. A mistyped rollout variable makes executable_for raise
    (CLAUDE.md section 3); sign-in must not break on it, so the answer fails closed to the families that have no rollout
    and the error is logged."""
    from .intake.families import ROLLOUT_GATED
    from .output_profile import PROFILES, executable_for
    try:
        families = executable_for(account_id)
    except ValueError as exc:
        if str(exc) not in _ME_ROLLOUT_LOGGED:           # once per distinct message, not a traceback on every /me call
            _ME_ROLLOUT_LOGGED.add(str(exc))
            logging.getLogger(__name__).error('output rollout is misconfigured (%s); offering only the ungated output types', exc)
        families = frozenset(f for f in PROFILES if f not in ROLLOUT_GATED)
    page_types = sorted({pt for f in families for pt in PROFILES[f].page_types})
    return {'output_types': sorted(families), 'page_types': page_types}

def _characters_screen(account_id: str) -> dict:
    """{'saved_characters': True} where the character library runs (the gate of worker_tasks: game_video.video_enabled), else
    nothing. As voice.screen: a mistyped flag must not break sign-in, so it is logged and the screen is not offered."""
    from . import game_video as GV
    from .pricing import owner_account
    try:
        on = owner_account(account_id) and GV.video_enabled(account_id)
    except ValueError as exc:
        logging.getLogger(__name__).error('SAVED_CHARACTERS_FLAG_INVALID %s', exc)
        return {}
    return {'saved_characters': True} if on else {}


@app.get('/api/v28/me')
def v28_me(request: Request) -> dict:
    try:
        token = _v28_bearer(request)
        a = _v28.account(token)
        # is_founder (owner 2026-11-21): the workspace shows the technical blocks of a failed build -- raw error text,
        # check names, repair stop reasons -- to the owner's account only. The same check as everywhere (_founder).
        payload = {'id': a.id, 'email': a.email, 'created_at': a.created_at, 'subscription': _v28.subscription(token=token),
                   'is_founder': _founder(a.id)}
        payload.update(_me_outputs(a.id))
        if _customer_files_on(a.id):                # absent for everyone else: the payload is what it was
            payload['customer_files'] = True
        from .intake import voice
        payload.update(voice.screen(a.id))             # only when this account's recordings are transcribed here
        from .own_pictures import screen as own_screen
        payload.update(own_screen(a.id))               # own_pictures: the composer's hint, only where the flag is on
        from .attachments import MAX_PER_MESSAGE
        payload['max_images_per_message'] = MAX_PER_MESSAGE      # the composer reads the limit here, never its own number
        payload.update(_profiles.me_fields(a.id))      # display_name, preferred_lang, business_name; each null until given
        payload.update(_characters_screen(a.id))       # `saved_characters`: only where the character library runs
        identity = getattr(getattr(_v28, 'accounts', None), 'identity', None)
        if identity is not None:
            payload.update(identity.account_state(a.id))
        return payload
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc

@app.get('/api/v28/me/profile')
def v28_profile_get(request: Request) -> dict:
    """The signed-in account's own profile. The account comes from the session; the route takes no identifier.
    Before migration 054 the read raises ProfileNotReady, answered 503 by _profile_not_ready below."""
    try:
        account = _v28.account(_v28_bearer(request))
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    profile = _profiles.get(account.id)
    return {'profile': profile.to_dict() if profile else None}

@app.put('/api/v28/me/profile')
def v28_profile_put(req: V28ProfileRequest, request: Request) -> dict:
    """Replace the signed-in account's own profile (name, language, business). Another account's row cannot be named."""
    try:
        account = _v28.account(_v28_bearer(request))
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    try:
        profile = _profiles.save(account.id, display_name=req.display_name, preferred_lang=req.preferred_lang,
                                 business_name=req.business_name)
    except ProfileError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {'profile': profile.to_dict()}

@app.exception_handler(ProjectLifecycleError)
def _project_gone(request: Request, exc: ProjectLifecycleError) -> JSONResponse:
    """A second tab on a deleted project (2026-12-26): every route that resolves the project answers 410 in words, never a
    500. Only deletion is answered here; anything else (an archived project) behaves as it did."""
    if 'deleted' not in str(exc):
        raise exc
    words = {'message': 'הפרויקט הזה נמחק.', 'message_en': 'This project was deleted.', 'message_ar': 'تم حذف هذا المشروع.'}
    said = words[{'he': 'message', 'en': 'message_en', 'ar': 'message_ar'}[_lang(request)]]
    return JSONResponse({'detail': {'error': 'project_gone', **words, 'message': said}}, status_code=410)

@app.exception_handler(ProfileNotReady)
def _profile_not_ready(request: Request, exc: ProfileNotReady) -> JSONResponse:
    """Code ahead of its migration (054) on the profile routes: a known, explained state, never a server error (as
    _conversation_store). GET /api/v28/me and sign-up never reach here: me_fields reports profile_ready false instead."""
    return JSONResponse({'detail': {'error': 'profile_not_ready', 'missing_migration': exc.migration,
                                    'message': 'The profile is not installed on this server yet; try again later.'}},
                        status_code=503)

def _owner_guard(request: Request, what: str):
    """The owner-only gate of the cost reports: the founder account only (pricing.m5_founder_account): any other
    signed-in account gets 403 before anything is read, no session gets 401. Returns (pool, founder ids)."""
    try:
        account = _v28.account(_v28_bearer(request))
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    if not _founder(account.id):
        raise HTTPException(403, 'This report is for the owner account only.')
    if _v28_pool is None:
        raise HTTPException(503, f'The {what} reads the durable database (PostgreSQL), which is not configured here.')
    from .pricing import _FOUNDER_DEFAULT
    return _v28_pool, {x.strip() for x in os.getenv('OMNI_FOUNDER_ACCOUNT_IDS', _FOUNDER_DEFAULT).split(',') if x.strip()}


def _owner_cost_report(request: Request, days: int, scope: str) -> dict:
    """The owner, 2026-11-26: what builds cost us. The founder account only (_owner_guard). No account id, e-mail,
    prompt or project id leaves (omni_prod.owner_costs)."""
    pool, ids = _owner_guard(request, 'cost report')
    from .owner_costs import cost_report
    try:
        return cost_report(pool, days=days, scope=scope, founder_ids=ids)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get('/api/v28/owner/usage')
def v28_owner_usage(request: Request, days: int = 30):
    """The owner, 2026-11-29: what each account's actions cost us, per action type (omni_prod.owner_costs.usage_by_account_action).
    Read-only, founder account only, never served to a customer."""
    from fastapi.encoders import jsonable_encoder
    pool, _ids = _owner_guard(request, 'usage report')
    from .owner_costs import usage_by_account_action
    try:
        report = usage_by_account_action(pool, days=days)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return JSONResponse(jsonable_encoder(report), headers={'Cache-Control': 'private, no-store'})


@app.get('/api/v28/owner/costs')
def v28_owner_costs(request: Request, days: int = 14, scope: str = 'all'):
    from fastapi.encoders import jsonable_encoder
    return JSONResponse(jsonable_encoder(_owner_cost_report(request, days, scope)),
                        headers={'Cache-Control': 'private, no-store'})


@app.get('/owner/costs', response_class=HTMLResponse)
def owner_costs_page(request: Request, days: int = 14, scope: str = 'all'):
    from .owner_costs import render_html
    return HTMLResponse(render_html(_owner_cost_report(request, days, scope)),
                        headers={'Cache-Control': 'private, no-store'})


@app.get('/api/v28/me/subscription')
def v28_subscription(request: Request) -> dict:
    try:
        return _v28.subscription(token=_v28_bearer(request))
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc

@app.post('/api/v28/admin/subscription')
def v28_admin_subscription(req: V28PlanAdminRequest, request: Request) -> dict:
    expected = os.getenv('OMNI_BILLING_ADMIN_KEY', '')
    provided = request.headers.get('x-148ai-billing-admin-key', '')
    if not expected or not provided or not hmac.compare_digest(expected, provided):
        raise HTTPException(403, 'billing admin authorization required')
    try:
        return _v28.assign_plan_admin(user_id=req.user_id, plan=req.plan)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

@app.post('/api/v28/projects')
def v28_create_project(req: V26ProjectCreateRequest, request: Request) -> dict:
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        # Project count is not a spend authorization. Users may maintain as
        # many projects as they need; builds retain separate cost and execution
        # admission controls. No external model call occurs on project create.
        mark = _two_gate_flow_mark(account.id)
        if mark is None:
            project = _v28.create_project(token=token, title=req.title)
        else:
            project = _v28.create_project(token=token, title=req.title, in_transaction=mark)
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    except FlowMarkNotWritten as exc:
        logging.getLogger(__name__).error('project NOT created: its two-gate flow mark could not be written', exc_info=True)
        raise HTTPException(503, detail={'error': 'project_not_created',
                                         'message': 'The project was not created: its approval state could not be '
                                                    'saved. Nothing was saved; please try again.'}) from exc
    return project


class FlowMarkNotWritten(RuntimeError):
    """The two-gate flow mark failed inside the project-creation transaction; the project was rolled back."""


def _two_gate_flow_mark(account_id):
    """Founder 2026-10-28 (option b), Matt 2026-10-28: EVERY project created from now on is on the two-gate flow,
    whatever path it then takes (conversation or guided questions). The mark is a hidden assistant row
    (interpretation.system) written in the SAME transaction as the project row: if the write fails, the project is
    rolled back and creation fails -- there is never a project without its mark (an unmarked project would take the
    earlier path with no spec approval and no verifier). Returns the in-transaction writer, or None when there is no
    durable backend at all (no pool: no durable build path to gate). A durable backend without the conversation
    schema refuses creation (503 from _conversation_store) rather than create an unmarked project."""
    from .intake import approval_flow as AF
    if _v28_pool is None:
        return None
    store = _conversation_store()                      # 503 conversation_not_ready: no project is created

    def write(conn, project) -> None:
        try:
            row = store.add_message(project_id=project.id, account_id=account_id, role='assistant', content='',
                                    interpretation={'flow': AF.FLOW, 'system': 'project_created'},
                                    request_key=f'flow-mark:{project.id}', conn=conn)
        except Exception as exc:
            raise FlowMarkNotWritten(str(exc)) from exc
        if not row or (row.get('interpretation') or {}).get('flow') != AF.FLOW:
            raise FlowMarkNotWritten('the flow mark row was not stored')
    return write

@app.get('/api/v28/projects')
def v28_projects(request: Request) -> dict:
    try:
        return {'projects': _v28.list_projects(token=_v28_bearer(request))}
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc

@app.get('/api/v28/projects/search')
def v28_search_projects(request: Request, q: str = '', include_archived: bool = False) -> dict:
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        lifecycle = getattr(_v28.accounts, 'project_lifecycle', None)
        if lifecycle is None:
            raise HTTPException(503, 'durable project lifecycle requires PostgreSQL creator persistence')
        return {'projects': [p.__dict__ for p in lifecycle.search_projects(owner_id=account.id, query=q, include_archived=include_archived)]}
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc

@app.patch('/api/v28/projects/{project_id}')
def v28_rename_project(project_id: str, req: V28ProjectRenameRequest, request: Request) -> dict:
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        lifecycle = getattr(_v28.accounts, 'project_lifecycle', None)
        if lifecycle is None:
            raise HTTPException(503, 'durable project lifecycle requires PostgreSQL creator persistence')
        return lifecycle.rename_project(owner_id=account.id, project_id=project_id, title=req.title).__dict__
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc

@app.post('/api/v28/projects/{project_id}/archive')
def v28_archive_project(project_id: str, request: Request) -> dict:
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        lifecycle = getattr(_v28.accounts, 'project_lifecycle', None)
        if lifecycle is None:
            raise HTTPException(503, 'durable project lifecycle requires PostgreSQL creator persistence')
        return lifecycle.archive_project(owner_id=account.id, project_id=project_id).to_dict()
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc

@app.post('/api/v28/projects/{project_id}/unarchive')
def v28_unarchive_project(project_id: str, request: Request) -> dict:
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        lifecycle = getattr(_v28.accounts, 'project_lifecycle', None)
        if lifecycle is None:
            raise HTTPException(503, 'durable project lifecycle requires PostgreSQL creator persistence')
        return lifecycle.unarchive_project(owner_id=account.id, project_id=project_id).to_dict()
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc

def _clean_up_previews(previews: list) -> None:
    """The containers of a deleted project's stopped previews, on the host that runs each. The preview is already closed;
    a cleanup that cannot be enqueued is logged, never an error of the deletion (which is committed)."""
    redis_url = os.getenv('OMNI_REDIS_URL', 'redis://127.0.0.1:6379/0')
    for preview_id, host in previews:
        try:
            enqueue_build(redis_url, "omni_prod.worker_tasks.stop_preview_task", preview_id,
                          job_id=f'stop-{preview_id}-{uuid.uuid4().hex[:8]}',
                          **({'queue_name': preview_host_queue(host)} if host else {}))
        except Exception:
            logging.getLogger(__name__).warning('preview %s of a deleted project: cleanup was not enqueued', preview_id,
                                                exc_info=True)

@app.delete('/api/v28/projects/{project_id}', status_code=202)
def v28_delete_project(project_id: str, request: Request, reason: str = 'user_request') -> dict:
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        lifecycle = getattr(_v28.accounts, 'project_lifecycle', None)
        if lifecycle is None:
            raise HTTPException(503, 'durable project lifecycle requires PostgreSQL creator persistence')
        state = lifecycle.delete_project(owner_id=account.id, project_id=project_id, reason=reason).to_dict()
        if _v28_pool is not None:
            _clean_up_previews(after_deletion(_v28_pool, _v28.subscriptions, owner_id=account.id, project_id=project_id))
        return state
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ProjectBusyError as exc:
        raise HTTPException(409, detail={'error': 'project_busy', 'message': str(exc)}) from exc

@app.post('/api/v28/projects/{project_id}/undelete')
def v28_undelete_project(project_id: str, request: Request) -> dict:
    """Undo a deletion (/restore is taken: it restores a version)."""
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        lifecycle = getattr(_v28.accounts, 'project_lifecycle', None)
        if lifecycle is None:
            raise HTTPException(503, 'durable project lifecycle requires PostgreSQL creator persistence')
        return lifecycle.restore_deleted_project(owner_id=account.id, project_id=project_id).to_dict()
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except RestoreExpiredError as exc:
        raise HTTPException(410, detail={'error': 'restore_expired', 'message': str(exc)}) from exc

@app.get('/api/v28/projects/{project_id}/state')
def v28_project_state(project_id: str, request: Request) -> dict:
    try:
        token = _v28_bearer(request)
        account = _v28.account(token)
        lifecycle = getattr(_v28.accounts, 'project_lifecycle', None)
        if lifecycle is None:
            raise HTTPException(503, 'durable project lifecycle requires PostgreSQL creator persistence')
        return lifecycle.project_state(owner_id=account.id, project_id=project_id).to_dict()
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc

@app.post('/api/v28/projects/{project_id}/build')
def v28_build(project_id: str, req: V27BuildRequest, request: Request) -> dict:
    _reject_legacy_sync_build()
    try:
        return _v28.build(token=_v28_bearer(request), project_id=project_id, prompt=req.prompt, target_markets=tuple(req.target_markets))
    except PermissionError as exc:
        raise HTTPException(402, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

@app.get('/api/v28/projects/{project_id}/history')
def v28_history(project_id: str, request: Request) -> dict:
    try:
        token = _v28_bearer(request)
        versions = _v28.history(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    if _v28_pool is not None and versions:
        # What each version IS, for the workspace's "what was built" panel:
        # title, summary and requirement texts from its stored ProductSpec.
        try:
            _, key = _v28.resolve_project_key(token=token, project_id=project_id)
            from .spec_repository import spec_summaries
            summaries = spec_summaries(_v28_pool, project_id=key, version_ids=[v['id'] for v in versions])
            for v in versions:
                v.update(summaries.get(v['id'], {}))
        except Exception:
            logging.getLogger(__name__).exception('version spec summaries unavailable')
    return {'project_id': project_id, 'versions': versions}

@app.post('/api/v28/projects/{project_id}/patch')
def v28_patch(project_id: str, req: V25PatchRequest, request: Request) -> dict:
    try:
        return _v28.patch(token=_v28_bearer(request), project_id=project_id, payload={'files': req.files}, message=req.message)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except (KeyError, ValueError) as exc:
        raise HTTPException(400, str(exc)) from exc

@app.post('/api/v28/projects/{project_id}/restore')
def v28_restore(project_id: str, req: V26RestoreRequest, request: Request) -> dict:
    try:
        if _v28_pool is not None and getattr(_v28.engine.workspace, 'pool', None) is not None:
            from .spec_repository import restore_version_with_spec
            _, key = _v28.resolve_project_key(token=_v28_bearer(request), project_id=project_id)
            v = restore_version_with_spec(_v28_pool, _v28.engine.workspace, project_id=key, version_id=req.version_id)
            return {'project_id': project_id, 'version_id': v.id, 'parent_id': v.parent_id, 'checksum': v.checksum}
        return _v28.restore(token=_v28_bearer(request), project_id=project_id, version_id=req.version_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, 'version not found') from exc

@app.get('/api/v28/projects/{project_id}/export')
def v28_export(project_id: str, request: Request, version_id: str | None = None):
    try:
        payload = _v28.export(token=_v28_bearer(request), project_id=project_id, version_id=version_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, 'project/version not found') from exc
    return StreamingResponse(_zip_pieces(payload), media_type='application/zip', headers={'Content-Disposition': f'attachment; filename="{project_id}-148ai.zip"'})

EXPORT_PIECE_BYTES = 256 * 1024

def _zip_pieces(payload: bytes):
    """The same bytes in pieces: Vercel refuses a response of more than 4.5 MB that is sent whole (vercel.com/docs/functions/limitations), and a game with many pictures is larger.
    Slices, not io.BytesIO: iterating that splits a zip at every 0x0A byte."""
    for start in range(0, len(payload), EXPORT_PIECE_BYTES):
        yield payload[start:start + EXPORT_PIECE_BYTES]

@app.get('/api/v28/projects/{project_id}/rights')
def v28_rights(project_id: str, request: Request) -> dict:
    try:
        return _v28.rights_status(token=_v28_bearer(request), project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc

@app.post('/api/v28/projects/{project_id}/rights/original-alternative')
def v28_original_alternative(project_id: str, req: V27OriginalizeRequest, request: Request) -> dict:
    try:
        return _v28.original_alternative(token=_v28_bearer(request), project_id=project_id, prompt=req.prompt)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc

@app.post('/api/v28/projects/{project_id}/branding')
def v28_branding(project_id: str, req: V28BrandingRequest, request: Request) -> dict:
    _signed_in(request)        # S4.5: a bad token is 401, not the plan refusal's 402
    try:
        return _v28.set_project_branding(token=_v28_bearer(request), project_id=project_id, visible=req.visible, white_label_name=req.white_label_name)
    except PermissionError as exc:
        raise HTTPException(402, str(exc)) from exc

@app.post('/api/v28/projects/{project_id}/usage/quote')
def v28_usage_quote(project_id: str, req: V28UsageQuoteRequest, request: Request) -> dict:
    _signed_in(request)        # S4.5: a bad token is 401, not the quote refusal's 400
    try:
        d = _v28.authorize_live_usage(token=_v28_bearer(request), project_id=project_id, cost_class=req.cost_class, credits=req.credits,
            category=req.category, estimated_cost_usd=req.estimated_provider_cost_usd)
        return d.__dict__
    except (ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc)) from exc

@app.post('/api/v28/projects/{project_id}/promote')
def v28_promote(project_id: str, request: Request, version_id: str | None = None) -> dict:
    _reject_unbacked_publish()
    try:
        return _v28.promote(token=_v28_bearer(request), project_id=project_id, version_id=version_id)
    except PermissionError as exc:
        raise HTTPException(409, str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(404, 'project/version not found') from exc

#
# M1 Revision 2: durable asynchronous build pipeline (P0-1).
#
# DEVIATION FROM THE PASTED PATCH: the master directive and the pasted patch
# both specify POST /api/v28/projects/{project_id}/build. That exact path
# already exists above (v28_build, line ~941) as the working, tested,
# zero-cost synchronous/deterministic build used by the Free tier and
# test_v28_148ai_launch.py's build assertions. FastAPI/Starlette match routes
# in registration order, so appending a second handler at the identical
# path+method would not fail loudly -- the old handler would simply keep
# matching every request and the new async handler would be permanently
# unreachable dead code, which is exactly the kind of silent, undetectable
# "fake success" the directive prohibits. The POST endpoint is mounted at
# /api/v28/projects/{project_id}/builds (plural, matching the status GET's
# existing pluralization) instead. The GET status endpoint path is applied
# exactly as specified since no collision exists there.
#
def _enqueue_build(redis_url: str, build_id: str, account_id) -> None:
    """Send an admitted build to the build queue. The owner 2026-12-12: his builds' queue limit is past the 90-minute
    ceiling (queueing.build_job_timeout); every other account keeps BUILD_JOB_TIMEOUT_SECONDS."""
    enqueue_build(redis_url, "omni_prod.worker_tasks.execute_live_build_job", build_id, job_id=build_id,
                  timeout=build_job_timeout(account_id))


# The worker (omni_prod/worker_tasks.py::execute_live_build_job) runs the
# same verification + quality + security + rights gates as v28_live_build and
# is the only build path in async mode (see _async_build_mode()). If Redis is
# unavailable at enqueue time the build is still durably accepted; the
# outbox relay (python -m omni_prod.build_outbox_relay) dispatches it later.

_M5_BUILD_CREDITS = 60
# Reviewer/memory mode only: plan previews still compile real contracts, but a
# durable build always re-reads them from PostgreSQL.
_memory_build_contracts = MemoryBuildContractRepository()

def _internal_qa_funding(account_id: str):
    """(policy, entitled): one QA-funding decision for plan view and admission."""
    from .qa_budget import QABudgetPolicy, entitled_account
    policy = QABudgetPolicy.from_env()
    try:
        return policy, entitled_account(_v28_pool, policy, account_id)
    except Exception as exc:
        logging.getLogger(__name__).exception('internal entitlement lookup failed')
        raise HTTPException(503, detail={'error': 'qa_entitlement_store_unavailable'}) from exc


class V28CapabilityDismissal(BaseModel):
    """The plan screen's "I did not ask for this" button (owner approval 2026-12-21; omni_prod/capability_dismissal.py)."""
    brief_revision: int = Field(ge=1)
    key: str = Field(min_length=1, max_length=80)
    action: Literal['dismiss', 'restore'] = 'dismiss'


class V28PlanRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=_PROMPT_MAX)
    # Directive 2026-10-09 §4-5: plan from the approved discovery brief. The
    # contract prompt then carries the brief's requirements and fingerprint.
    brief_revision: int | None = Field(default=None, ge=1)


# ---- Discovery conversation + ProjectBrief + approval (directive 2026-10-09 §4-5)

class V28DiscoveryStart(BaseModel):
    prompt: str = Field(min_length=12, max_length=8000)
    mode: str = Field(default='guided', pattern='^(guided|recommend)$')
    request_key: str | None = Field(default=None, max_length=80)
    expected_revision: int | None = Field(default=None, ge=0)


class V28DiscoveryAnswers(BaseModel):
    revision: int = Field(ge=1)
    answers: dict[str, str] = Field(default_factory=dict)
    request_key: str | None = Field(default=None, max_length=80)


class V28ApprovalRequest(BaseModel):
    build_contract_id: str = Field(min_length=1, max_length=160)
    brief_revision: int = Field(ge=1)


def _brief_repo():
    from .brief_repository import PostgresBriefRepository
    if _v28_pool is None:
        raise HTTPException(503, detail={'error': 'durable_backend_required'})
    return PostgresBriefRepository(_v28_pool)


def _lang(request: Request) -> str:
    # 2026-11-22: the platform speaks Hebrew, English and Arabic. A text the server has only in Hebrew and English is
    # sent to an Arabic customer in English ('he' if lang == 'he' else 'en'), never in Hebrew.
    lang = (request.query_params.get('lang') or '').lower()
    return 'en' if lang.startswith('en') else 'ar' if lang.startswith('ar') else 'he'


def _discovery_view(row, lang: str) -> dict:
    from . import discovery as d
    brief = row.brief
    group, questions = d.panel_group(brief)        # warehouse 113: the chat's own next question, one source
    answered = []
    for q in d.QUESTIONS:
        f = brief.fields.get(q.field)
        if f:
            answered.append({**q.to_dict(lang), 'value': f['value'], 'value_label': d._label(q, f['value'], lang),
                             'source': f['source']})
    return {
        'brief': row.to_dict(), 'prompt': brief.prompt, 'mode': brief.mode,
        'group': group, 'group_title': (d.GROUP_TITLES_AR[group] if lang == 'ar' else d.GROUP_TITLES[group][0 if lang != 'en' else 1]) if group else None,
        'questions': [{**q.to_dict(lang), 'suggested': brief.hints.get(q.field)} for q in questions],
        'answered': answered, 'complete': row.complete,
        'progress': {'answered': len(answered), 'remaining': len(d.pending(brief))},
        'summary': d.summary(brief, lang) if row.complete else None,
        'photos': _photo_view(brief, lang),
        'logo': _logo_view(brief, lang),
    }


def _discovery_account(request: Request, project_id: str):
    token = _v28_bearer(request)
    try:
        account, _ = _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    return account


@app.post('/api/v28/projects/{project_id}/discovery')
def v28_discovery_start(project_id: str, req: V28DiscoveryStart, request: Request) -> dict:
    """Start (or restart) the discovery conversation for a request. Costs
    nothing (deterministic engine). Every change is a new brief revision."""
    from . import discovery as d
    from .brief_repository import StaleBrief
    account = _discovery_account(request, project_id)
    repo = _brief_repo()
    current = repo.latest(project_id)
    expected = req.expected_revision if req.expected_revision is not None else (current.revision if current else 0)
    fresh = d.start(req.prompt, req.mode)
    from .capability_dismissal import carry_over
    carry_over(fresh, current.brief if current else None)       # the request rewritten from new words keeps what the customer removed
    try:
        row = repo.save(project_id=project_id, account_id=account.id, brief=fresh,
                        expected_revision=expected, request_key=req.request_key)
    except StaleBrief as exc:
        raise HTTPException(409, detail={'error': 'brief_stale', 'message': str(exc)}) from exc
    return _discovery_view(row, _lang(request))


@app.get('/api/v28/projects/{project_id}/discovery')
def v28_discovery_get(project_id: str, request: Request) -> dict:
    """The latest brief revision: a refresh or another device resumes here."""
    _discovery_account(request, project_id)
    row = _brief_repo().latest(project_id)
    if row is None:
        raise HTTPException(404, detail={'error': 'no_discovery'})
    return _discovery_view(row, _lang(request))


@app.post('/api/v28/projects/{project_id}/discovery/answers')
def v28_discovery_answer(project_id: str, req: V28DiscoveryAnswers, request: Request) -> dict:
    """Answer, delegate ("__delegate__"), skip ("") or change earlier answers.
    Compare-and-set on `revision`: a stale tab gets 409 instead of overwriting."""
    from . import discovery as d
    from .brief_repository import StaleBrief
    account = _discovery_account(request, project_id)
    repo = _brief_repo()
    current = repo.latest(project_id)
    if current is None:
        raise HTTPException(404, detail={'error': 'no_discovery'})
    if current.revision != req.revision:
        if req.request_key:
            try:  # a retried submission returns the revision it already made
                return _discovery_view(repo.save(project_id=project_id, account_id=account.id, brief=current.brief,
                                                 expected_revision=-1, request_key=req.request_key), _lang(request))
            except StaleBrief:
                pass
        raise HTTPException(409, detail={'error': 'brief_stale', 'revision': current.revision,
                                         'message': 'The request was changed elsewhere. Reload to continue.'})
    try:
        brief = d.answer(current.brief, req.answers)
    except ValueError as exc:
        raise HTTPException(422, detail={'error': 'invalid_answer', 'message': str(exc)}) from exc
    try:
        row = repo.save(project_id=project_id, account_id=account.id, brief=brief, expected_revision=current.revision,
                        request_key=req.request_key)
    except StaleBrief as exc:
        raise HTTPException(409, detail={'error': 'brief_stale', 'message': str(exc)}) from exc
    return _discovery_view(row, _lang(request))


# ---- photos from Unsplash: the customer picks (the owner, 2026-11-30; omni_prod/photo_picker.py) ----------------------
class V28PhotoSearch(BaseModel):
    place: str = Field(min_length=1, max_length=20)
    query: str | None = Field(default=None, max_length=100)     # the customer's own search words, when they typed some


class V28PhotoChoice(BaseModel):
    revision: int = Field(ge=1)
    place: str = Field(min_length=1, max_length=20)
    photo_id: str | None = Field(default=None, max_length=40)   # the photo the customer tapped
    generate: bool = False                                      # or: "make it for me" (the existing image path)
    request_key: str | None = Field(default=None, max_length=80)


def _photo_view(brief, lang: str):
    from . import photo_picker as pp
    view = pp.view(brief, lang)
    if view is not None:
        view['configured'] = bool(os.getenv('UNSPLASH_ACCESS_KEY', '').strip())
    return view


def _photo_client():
    """The Unsplash client of this process: the key from the environment, the hourly budget in the counter store every
    instance shares (a budget each instance counts alone is N budgets)."""
    from .providers import unsplash as U
    return U.UnsplashClient(budget=U.SharedBudget(_rate_limiter, U.budget_limit()))


def _photo_translate():
    """The one-line translation of the photo search words, as a LAZY callable on `_routed_gateway()`, never the live-build
    builder: a photo search needs no live build and no sandbox, and the API on Vercel runs without OMNI_ENABLE_LIVE_BUILD by
    design (the logo's bug of 2026-12-13/15, `OMNI_ENABLE_LIVE_BUILD=1 is required` as a bare 500, was here too for every
    search in Hebrew). One call asks for exactly 30 tokens and is never continued; a gateway that cannot be built is the
    named `translation_not_configured` (503)."""
    from . import photo_picker as pp
    box: list = []                  # the gateway, built on the first search that is not English

    def translate(text: str) -> str:
        if not box:
            try:
                box.append(pp.gateway_translate(_routed_gateway(continuation_bound=0), exact_cap=True))
            except (ValueError, RuntimeError, KeyError, TypeError, ArithmeticError) as exc:   # a model configuration that cannot be built (a malformed amount is decimal.InvalidOperation)
                logging.getLogger('omni.photos').error('PHOTO_TRANSLATION_NOT_CONFIGURED %s', type(exc).__name__)
                raise pp.PickerError('translation_not_configured', 'the search words could not be translated: the model '
                                     f'service is not configured here ({type(exc).__name__})') from None
        return box[0](text)
    return translate


# A 503 of the logo and photo cards in the customer's language (the screen shows detail.messages[lang]). The sentences say
# what is missing in plain words, with no setting name. The English `message` beside them is for the log and the API: it
# may name a setting, a package or a non-secret value such as the image model's name, and it never carries a secret.
_UNAVAILABLE_SAID = {
    'logo_storage_unavailable': ('עיצוב הלוגו לא זמין כרגע: חסר אצלנו מקום שמירה לתמונות. זו תקלה אצלנו, לא אצלכם, ולא חויבתם.',
                                 'Logo design is not available right now: our image storage is missing. The problem is ours, and you were not charged.',
                                 'تصميم الشعار غير متاح حاليًا: مساحة حفظ الصور غير جاهزة لدينا. المشكلة لدينا، ولم يتم خصم أي مبلغ.'),
    'logo_ledger_not_wired': ('עיצוב הלוגו לא זמין כרגע: רישום העלויות שלו לא מחובר אצלנו. זו תקלה אצלנו, ולא חויבתם.',
                              'Logo design is not available right now: its cost record is not connected on our side. You were not charged.',
                              'تصميم الشعار غير متاح حاليًا: سجل تكاليفه غير موصول لدينا. لم يتم خصم أي مبلغ.'),
    'durable_backend_required': ('עיצוב הלוגו לא זמין כרגע: מסד הנתונים שלנו לא מחובר. זו תקלה אצלנו, ולא חויבתם.',
                                 'Logo design is not available right now: our database is not connected. You were not charged.',
                                 'تصميم الشعار غير متاح حاليًا: قاعدة بياناتنا غير موصولة. لم يتم خصم أي مبلغ.'),
    'LogoConfigError': ('עיצוב הלוגו עוד לא מוכן אצלנו: שירות יצירת התמונות לא מוגדר. זו תקלה אצלנו, ולא חויבתם.',
                        'Logo design is not ready on our side yet: the image service is not set up. You were not charged.',
                        'تصميم الشعار ليس جاهزًا لدينا بعد: خدمة إنشاء الصور غير مُعدّة. لم يتم خصم أي مبلغ.'),
    'logo_spend_disabled': ('עיצוב לוגו בתשלום כבוי כרגע אצלנו. לא חויבתם. אפשר להמשיך עם לוגו טקסט.',
                            'Paid logo sketches are switched off on our side right now. You were not charged; you can keep the text logo.',
                            'رسومات الشعار المدفوعة متوقفة لدينا حاليًا. لم يتم خصم أي مبلغ، ويمكنكم الإبقاء على الشعار النصي.'),
    'logo_dependency_missing': ('עיצוב הלוגו לא זמין כרגע: רכיב תוכנה שהוא צריך חסר אצלנו. זו תקלה אצלנו, ולא חויבתם על הצעד הזה.',
                                'Logo design is not available right now: a software component it needs is missing on our side. You were not charged for this step.',
                                'تصميم الشعار غير متاح حاليًا: مكوّن برمجي يحتاجه غير موجود لدينا. لم يتم خصم أي مبلغ عن هذه الخطوة.'),
    'translation_not_configured': ('לא הצלחנו לתרגם את המילים לאנגלית: שירות התרגום לא מוגדר אצלנו. זו תקלה אצלנו, ולא חויבתם. אפשר לכתוב באנגלית.',
                                   'We could not translate the words into English: the translation service is not set up on our side. You were not charged; you can write in English.',
                                   'لم نتمكن من ترجمة الكلمات إلى الإنجليزية: خدمة الترجمة غير مُعدّة لدينا. لم يتم خصم أي مبلغ، ويمكنكم الكتابة بالإنجليزية.'),
    'not_configured': ('חיפוש התמונות לא זמין כרגע: השירות לא מוגדר אצלנו. זו תקלה אצלנו, לא אצלכם.',
                       'Photo search is not available right now: the service is not set up on our side.',
                       'البحث عن الصور غير متاح حاليًا: الخدمة غير مُعدّة لدينا.'),
    'budget_store_unavailable': ('חיפוש התמונות לא זמין כרגע: מונה השימוש שלנו לא עונה. נסו שוב בעוד כמה דקות.',
                                 'Photo search is not available right now: our usage counter does not answer. Try again in a few minutes.',
                                 'البحث عن الصور غير متاح حاليًا: عدّاد الاستخدام لدينا لا يستجيب. حاولوا مرة أخرى بعد بضع دقائق.'),
}


def _said(code: str) -> dict:
    """{he, en, ar} for a named 503; an unknown code raises (no silent default: a new 503 needs its own sentence)."""
    he, en, ar = _UNAVAILABLE_SAID[code]
    return {'he': he, 'en': en, 'ar': ar}


def _unavailable(code: str, message: str, *, error: str | None = None) -> HTTPException:
    return HTTPException(503, detail={'error': error or code, 'message': message, 'messages': _said(code)})


def _photo_error(exc) -> HTTPException:
    from .providers import unsplash as U
    from .photo_picker import PickerError
    if isinstance(exc, PickerError):
        if exc.code == 'translation_not_configured':
            return _unavailable(exc.code, str(exc))
        status = 502 if exc.code.startswith('translation') else 422
        return HTTPException(status, detail={'error': exc.code, 'message': str(exc)})
    if exc.code in ('not_configured', 'budget_store_unavailable'):
        return _unavailable(exc.code, str(exc))
    status = {'not_configured': 503, 'budget_exhausted': 429, 'upstream_rate_limited': 429, 'bad_request': 422,
              'budget_store_unavailable': 503}.get(exc.code, 502)
    headers = {'Retry-After': str(exc.retry_after)} if exc.retry_after else None
    return HTTPException(status, detail={'error': exc.code, 'message': str(exc)}, headers=headers)


@app.post('/api/v28/projects/{project_id}/photos/search')
def v28_photos_search(project_id: str, req: V28PhotoSearch, request: Request) -> dict:
    """Up to nine Unsplash candidates for one slot of the site. Chooses nothing and records nothing."""
    from . import photo_picker as pp
    from .providers.unsplash import UnsplashError
    _discovery_account(request, project_id)
    row = _brief_repo().latest(project_id)
    if row is None:
        raise HTTPException(404, detail={'error': 'no_discovery'})
    try:
        _rate_limiter.enforce(request, pp.SEARCH_PER_ACCOUNT)
    except _RateLimited as exc:
        raise HTTPException(429, detail={'error': 'rate_limited'}, headers={'Retry-After': str(exc.verdict.retry_after)}) from exc
    try:
        return pp.offer(_photo_client(), row.brief, req.place, query=req.query,
                        translate=_photo_translate() if not pp.is_english(req.query or pp.query_source(row.brief, req.place)) else None)
    except (UnsplashError, pp.PickerError) as exc:
        raise _photo_error(exc) from exc


@app.post('/api/v28/projects/{project_id}/photos/choice')
def v28_photos_choice(project_id: str, req: V28PhotoChoice, request: Request) -> dict:
    """The customer's tap: the photo (its download tracked) or an explicit "generate it" for one slot. A new brief
    revision, so the approval binds to the choice and its credit."""
    from . import photo_picker as pp
    from .brief_repository import StaleBrief
    from .providers.unsplash import UnsplashError
    account = _discovery_account(request, project_id)
    repo = _brief_repo()
    current = repo.latest(project_id)
    if current is None:
        raise HTTPException(404, detail={'error': 'no_discovery'})
    if current.revision != req.revision:
        raise HTTPException(409, detail={'error': 'brief_stale', 'revision': current.revision,
                                         'message': 'The request was changed elsewhere. Reload to continue.'})
    if bool(req.photo_id) == bool(req.generate):
        raise HTTPException(422, detail={'error': 'one_choice', 'message': 'send a photo_id or generate=true, not both or neither'})
    brief = type(current.brief).from_dict(current.brief.to_dict())
    try:
        if req.generate:
            pp.generate(brief, req.place)
        else:
            pp.choose(_photo_client(), brief, req.place, req.photo_id)
    except (UnsplashError, pp.PickerError) as exc:
        raise _photo_error(exc) from exc
    try:
        row = repo.save(project_id=project_id, account_id=account.id, brief=brief, expected_revision=current.revision,
                        request_key=req.request_key)
    except StaleBrief as exc:
        raise HTTPException(409, detail={'error': 'brief_stale', 'message': str(exc)}) from exc
    return _discovery_view(row, _lang(request))


# ---- the logo: three cheap sketches, the customer picks one (the owner, 2026-11-30; omni_prod/logo_picker.py) ----------
class V28LogoOffer(BaseModel):
    revision: int = Field(ge=1)
    request_key: str | None = Field(default=None, max_length=80)


class V28LogoRevise(BaseModel):
    revision: int = Field(ge=1)
    option: str = Field(min_length=1, max_length=12)                # one of the options (sk_<n>) of the caller's own brief
    change: str = Field(min_length=1, max_length=200)               # the customer's own words, in any language
    request_key: str | None = Field(default=None, max_length=80)


class V28LogoChoice(BaseModel):
    revision: int = Field(ge=1)
    option: str | None = Field(default=None, max_length=12)         # the option the customer tapped (sk_<n>)
    decline: bool = False                                           # or: "no thanks, keep the text logo"
    request_key: str | None = Field(default=None, max_length=80)


def _logo_ledger():
    """The usage ledger of the logo sketches: a log, not a table (the owner, 2026-12-01, "לא צריך לאשר רק לחשב עלויות כרגע").
    provider_usage_events has a foreign key to a build's capability requirement (infra/postgres/017) and a sketch is paid
    before any build exists, so a table that fits is a schema decision, not made. Every paid sketch is one structured log line
    and an entry in the project's own brief (omni_prod/brand_logo/spend_log.py). One ledger per request."""
    from .brand_logo.spend_log import LogLedger
    return LogLedger()


def _logo_ready() -> bool:
    if _logo_ledger() is None:
        return False
    if os.getenv('OMNI_GOOGLE_IMAGE_MODEL', '').strip():       # the owner 2026-12-12: Google, never Replicate, once it is named
        from .brand_logo.sketcher import google_logo_problem
        return google_logo_problem(os.environ) is None      # not ready when commercial use is off or the model has no logo price row
    return bool(os.getenv('REPLICATE_API_TOKEN', '').strip())


def _logo_view(brief, lang: str):
    from . import logo_picker as lp
    view = lp.view(brief, lang)
    if view is not None:
        view['configured'] = _logo_ready()
    return view


def _logo_error(exc) -> HTTPException:
    """Every failure of a logo step is a NAMED status with a customer-readable message; the raw provider text is logged, not
    returned. 429 rate limited (Retry-After), 503 not configured, 502 the provider failed or its outcome is unknown."""
    if isinstance(exc, ModuleNotFoundError):     # first: the imports below need PIL themselves
        logging.getLogger('omni.logo').error('LOGO_DEPENDENCY_MISSING %s', exc.name)
        return _unavailable('logo_dependency_missing', f'the logo needs the Python package {exc.name!r}, which this server lacks')
    from .brand_logo.guard import ScriptToImageModel
    from .brand_logo.sketcher import LogoCapReached, LogoConfigError, SketchFailed, UploadedLogoWins
    from .brand_logo.kit import VectorFallbackRefused
    from .capability_executor import CapabilityOutcomeUnknown, CapabilityProviderFailure
    from .model_policy import ModelPolicyViolation
    from .providers.image_provider import AmbiguousSubmission, ProviderRateLimited
    code = getattr(exc, 'code', None)
    if isinstance(exc, (CapabilityProviderFailure, ProviderRateLimited, AmbiguousSubmission, ModelPolicyViolation)):
        logging.getLogger('omni.logo').warning('LOGO_PROVIDER_FAILURE %s :: %s', type(exc).__name__, str(exc)[:300])
    if isinstance(exc, LogoCapReached):
        return HTTPException(429, detail={'error': 'logo_cap_reached', 'message': str(exc)})
    if isinstance(exc, ProviderRateLimited):
        wait = max(1, int(getattr(exc, 'retry_after_seconds', None) or 60))
        return HTTPException(429, detail={'error': 'ProviderRateLimited', 'message': 'The image service is busy right now. '
                                          'Sketches of this request that were already made are kept and are not paid again; try again in a minute.'}, headers={'Retry-After': str(wait)})
    if isinstance(exc, CapabilityOutcomeUnknown):      # a subclass of CapabilityProviderFailure: asked first
        return HTTPException(502, detail={'error': 'CapabilityOutcomeUnknown', 'message': 'The image service did not answer '
                                          'clearly, so the sketch may or may not have been made and charged. It is not retried '
                                          'automatically; contact support before asking again.'})
    if isinstance(exc, CapabilityProviderFailure):
        return HTTPException(502, detail={'error': 'CapabilityProviderFailure', 'message': 'The image service refused a '
                                          'sketch. Sketches of this request that were already made are kept and are not paid again; the refused one was not charged. Change the request or try again later.'})
    if isinstance(exc, AmbiguousSubmission):
        return HTTPException(409, detail={'error': 'AmbiguousSubmission', 'message': 'An earlier sketch request for this '
                                          'project may still be in progress or its outcome is unknown; it is not paid twice.'})
    if isinstance(exc, ModelPolicyViolation):
        return HTTPException(503, detail={'error': 'logo_spend_disabled', 'message': 'Paid logo sketches are switched off on '
                                          'this server.', 'messages': _said('logo_spend_disabled')})
    if isinstance(exc, LogoConfigError):
        return _unavailable('LogoConfigError', str(exc))
    if isinstance(exc, (SketchFailed, VectorFallbackRefused)):
        return HTTPException(502, detail={'error': type(exc).__name__, 'message': str(exc)})
    if isinstance(exc, (ScriptToImageModel, UploadedLogoWins)):
        return HTTPException(422, detail={'error': type(exc).__name__, 'message': str(exc)})
    if code == 'translation_not_configured':
        return _unavailable(code, str(exc))
    status = 502 if ((code or '').startswith('translation') or code == 'integrity') else 422
    return HTTPException(status, detail={'error': code or 'logo_error', 'message': str(exc)})


def _logo_parts(project_id: str, account, *, paid: bool):
    """(store, provider, ledger) of one logo request. A paid step needs all three; each missing one is a named 503."""
    from . import logo_picker as lp
    storage = getattr(_v28.engine.workspace, 'storage', None)
    if storage is None:
        raise _unavailable('logo_storage_unavailable', 'the logo needs durable object storage')
    store = lp.LogoStore(storage, account.id, project_id)
    if not paid:
        return store, None, None
    ledger = _logo_ledger()
    if ledger is None:
        raise _unavailable('logo_ledger_not_wired', 'logo sketches are paid and no usage ledger is wired before a build exists')
    from .brand_logo.sketcher import build_provider
    from .providers.image_provider import PostgresSubmissionJournal
    if _v28_pool is None:
        raise _unavailable('durable_backend_required', 'paid logo sketches need the PostgreSQL submission journal')
    return store, build_provider(os.environ, journal=PostgresSubmissionJournal(_v28_pool), artifact_store=storage), ledger


def _logo_translate():
    """The one-line translation of the logo words, as a LAZY callable: the model gateway is built on the first call, which
    happens only for words that are not ASCII (logo_picker._english). It is `_routed_gateway()`, never the live-build
    builder: the offer needs no live build and no sandbox (production 2026-12-13: `OMNI_ENABLE_LIVE_BUILD=1 is required`
    escaped as a bare 500 here, before any image provider was reached). Each call asks for EXACTLY 30 output tokens
    (exact_cap: without it the catalog route asks the model for its own maximum, 16384 for some models) and is never
    continued (continuation_bound 0): one translation is one provider request, under the gateway's own spend policy; a gateway that cannot be built is the named `translation_not_configured`."""
    from . import logo_picker as lp
    from .photo_picker import PickerError
    box: list = []

    def translate(text: str) -> str:
        if not box:
            try:
                box.append(_routed_gateway(continuation_bound=0))
            except (ValueError, RuntimeError, KeyError, TypeError, ArithmeticError) as exc:   # bad or missing model configuration (a malformed amount is decimal.InvalidOperation)
                logging.getLogger('omni.logo').error('LOGO_TRANSLATION_NOT_CONFIGURED %s', type(exc).__name__)
                raise lp.LogoError('translation_not_configured', 'the words could not be translated: the model service '
                                   f'is not configured here ({type(exc).__name__})') from None
        try:
            return box[0].complete(system=lp.SYSTEM_FIELD, user=text, temperature=0.0, max_tokens=30, task='general',
                                exact_cap=True)
        except Exception as exc:
            raise PickerError('translation_failed', f'the words could not be translated ({type(exc).__name__})') from None
    return translate


def _logo_limit():
    from .rate_limits import HOUR, Limit
    return Limit('logo_sketch_account', 6, HOUR, 'account',
                 'Three sketches and a few changes are what one customer needs to choose a logo; 6 paid steps an hour per '
                 'account keeps one account from spending the platform\'s image budget.')


@app.get('/api/v28/projects/{project_id}/logo')
def v28_logo_get(project_id: str, request: Request) -> dict:
    """What the card shows: the three options (the pick grid), or the chosen logo. Reads the stored sketches; asks no model."""
    from . import logo_picker as lp
    account = _discovery_account(request, project_id)
    row = _brief_repo().latest(project_id)
    if row is None:
        raise HTTPException(404, detail={'error': 'no_discovery'})
    store, _, _ = _logo_parts(project_id, account, paid=False)
    rec = row.brief.assets.get(lp.KEY) or {}
    try:
        if rec.get('status') == 'chosen':
            return {'state': 'chosen', 'logo_svg': lp.chosen_logo_svg(row.brief, store), 'chosen': rec['chosen'],
                    **lp.grid(row.brief, store)}      # the options too: the customer may still pick another one
        if rec.get('status') == 'offered':
            return {'state': 'offered', **lp.grid(row.brief, store)}
    except (lp.LogoError, ModuleNotFoundError) as exc:
        raise _logo_error(exc) from exc
    raise HTTPException(404, detail={'error': 'nothing_offered'})


def _logo_step(project_id: str, request: Request, revision: int, request_key, fn, *, paid: bool):
    """One step on the latest brief: owner check, compare-and-set on the revision, the step, a new brief revision."""
    from . import logo_picker as lp
    from .brief_repository import StaleBrief
    from .photo_picker import PickerError
    try:
        from .brand_logo import guard, kit, sketcher          # PIL, numpy and fontTools: a missing one is a named 503
    except ModuleNotFoundError as exc:
        raise _logo_error(exc) from exc
    account = _discovery_account(request, project_id)
    repo = _brief_repo()
    current = repo.latest(project_id)
    if current is None:
        raise HTTPException(404, detail={'error': 'no_discovery'})
    if current.revision != revision:
        raise HTTPException(409, detail={'error': 'brief_stale', 'revision': current.revision,
                                         'message': 'The request was changed elsewhere. Reload to continue.'})
    if paid:
        try:
            _rate_limiter.enforce(request, _logo_limit())
        except _RateLimited as exc:
            raise HTTPException(429, detail={'error': 'rate_limited'}, headers={'Retry-After': str(exc.verdict.retry_after)}) from exc
    from .capability_executor import CapabilityProviderFailure
    from .model_policy import ModelPolicyViolation
    from .providers.image_provider import AmbiguousSubmission, ProviderRateLimited
    known = (lp.LogoError, PickerError, guard.ScriptToImageModel, sketcher.LogoCapReached, sketcher.LogoConfigError,
             sketcher.SketchFailed, sketcher.UploadedLogoWins, kit.VectorFallbackRefused,
             CapabilityProviderFailure, ProviderRateLimited, AmbiguousSubmission, ModelPolicyViolation)  # CapabilityOutcomeUnknown is a CapabilityProviderFailure
    known += (ModuleNotFoundError,)         # a library the logo needs is missing here (vtracer is imported at the trace)
    try:
        store, provider, ledger = _logo_parts(project_id, account, paid=paid)   # a logo configuration error is a named 503, not a bare 500
    except sketcher.LogoConfigError as exc:
        raise _logo_error(exc) from exc
    brief = type(current.brief).from_dict(current.brief.to_dict())
    try:
        out = fn(brief, store, provider, ledger)
    except known as exc:
        raise _logo_error(lp.LogoError(exc.code, str(exc)) if isinstance(exc, PickerError) else exc) from exc
    if hasattr(ledger, 'attach'):
        ledger.attach(brief, lp.KEY)              # a failed step spent too: its lines are in the log, and only the log
    try:
        row = repo.save(project_id=project_id, account_id=account.id, brief=brief, expected_revision=current.revision,
                        request_key=request_key)
    except StaleBrief as exc:
        raise HTTPException(409, detail={'error': 'brief_stale', 'message': str(exc)}) from exc
    return {'view': _discovery_view(row, _lang(request)), **(out or {})}


@app.post('/api/v28/projects/{project_id}/logo/offer')
def v28_logo_offer(project_id: str, req: V28LogoOffer, request: Request) -> dict:
    """The first round: three cheap sketches (paid, capped, ledgered). The business name never reaches the image model."""
    from . import logo_picker as lp

    def step(brief, store, provider, ledger):
        return lp.offer(brief, project_id=project_id, provider=provider, ledger=ledger, store=store, translate=_logo_translate())
    return _logo_step(project_id, request, req.revision, req.request_key, step, paid=True)


@app.post('/api/v28/projects/{project_id}/logo/revise')
def v28_logo_revise(project_id: str, req: V28LogoRevise, request: Request) -> dict:
    """One change to one option: one more cheap sketch, against the cap of six."""
    from . import logo_picker as lp

    def step(brief, store, provider, ledger):
        return lp.revise(brief, req.option, req.change, project_id=project_id, provider=provider, ledger=ledger,
                         store=store, translate=_logo_translate())
    return _logo_step(project_id, request, req.revision, req.request_key, step, paid=True)


@app.post('/api/v28/projects/{project_id}/logo/choice')
def v28_logo_choice(project_id: str, req: V28LogoChoice, request: Request) -> dict:
    """The customer's tap: ONLY the chosen sketch is traced and its kit built, or "keep the text logo". A new brief
    revision, so the approval binds to the choice (the kit's hash) and its colours."""
    from . import logo_picker as lp
    if bool(req.option) == bool(req.decline):
        raise HTTPException(422, detail={'error': 'one_choice', 'message': 'send an option or decline=true, not both or neither'})

    def step(brief, store, provider, ledger):
        if req.decline:
            lp.decline(brief)
            return {}
        return lp.choose(brief, req.option, project_id=project_id, provider=provider, ledger=ledger, store=store)
    # the trace is local and free; only a failed trace asks the paid vector model, and that needs the ledger
    return _logo_step(project_id, request, req.revision, req.request_key, step, paid=not req.decline)


# ---- Wave A: one continuous conversation (Unified Conversation OS) ---------

class V28ConversationMessage(BaseModel):
    message: str = Field(default='', max_length=20000)
    answers: dict[str, str] = Field(default_factory=dict)
    request_key: str | None = Field(default=None, max_length=80)
    attachment_ids: list[str] = Field(default_factory=list, max_length=20)   # = attachments.MAX_PER_MESSAGE
    brief_revision: int | None = Field(default=None, ge=1)
    # Gate 1 is NOT a conversation message (2026-10-28): its own route is POST .../spec-approval; this field is kept
    # for older clients and is routed to the same action (an empty message is valid with it).
    approve_spec: str | None = Field(default=None, pattern=r'^[0-9a-f]{64}$')


def _field_max_chars(model, field: str) -> int:
    """The max_length a request model declares for a text field: one number, read where the server enforces it."""
    bounds = [m.max_length for m in model.model_fields[field].metadata if getattr(m, 'max_length', None)]
    if len(bounds) != 1:
        raise RuntimeError(f'{model.__name__}.{field} must declare exactly one max_length')
    return int(bounds[0])


# The longest single message the conversation accepts (the owner, 2026-11-27): the customer's screen counts against this
# number, from the conversation view (`limits.message_chars`), so the counter and the refusal cannot drift apart.
CONVERSATION_MESSAGE_MAX_CHARS = _field_max_chars(V28ConversationMessage, 'message')


class V28SpecApproval(BaseModel):
    """Gate 1 (owner 2026-10-26): the customer approves the spec shown to them, by its fingerprint."""
    brief_fingerprint: str = Field(pattern=r'^[0-9a-f]{64}$')
    request_key: str | None = Field(default=None, max_length=80)
    # Michael 2026-11-10 condition 3: an incomplete fact canon is approved only with this box ticked.
    canon_ack: bool = False
    # owner 2026-11-16: the customer's approve (true) / reject (false) of each offered window
    windows: dict[str, bool] | None = Field(default=None, max_length=20)


class V28AttachmentUpload(BaseModel):
    kind: str = Field(default='image', max_length=20)
    data_base64: str = Field(min_length=8, max_length=4_300_000)
    annotation: dict | None = None


class V28HeroPreview(BaseModel):
    attachment_id: str = Field(min_length=4, max_length=80)
    description: str = Field(default='', max_length=2000)
    role: str = Field(default='other', pattern='^(person|product|place|other)$')


class V28HeroApprove(BaseModel):
    photo_sha256: str = Field(pattern='^[a-f0-9]{64}$')
    hero_sha256: str = Field(pattern='^[a-f0-9]{64}$')


class V28PhotoConsent(BaseModel):
    attachment_id: str = Field(min_length=4, max_length=80)
    choice: str = Field(pattern='^(video|draw|none)$')
    confirmed: bool = False
    version: str = Field(max_length=20)
    lang: str = Field(pattern='^(he|en|ar)$')


class V28HeroReject(BaseModel):
    photo_sha256: str = Field(pattern='^[a-f0-9]{64}$')


class V28LocateRequest(BaseModel):
    selection: dict


def _conversation_store():
    from .conversation.store import PostgresConversationStore, schema_ready
    if _v28_pool is None:
        raise HTTPException(503, detail={'error': 'durable_backend_required'})
    # Preview of 2026-10-11 00:22 UTC: a branch deployed before its migration
    # crashed with UndefinedTable (HTTP 500). Missing schema is a known,
    # explained state, never a server error.
    if not schema_ready(_v28_pool):
        raise HTTPException(503, detail={'error': 'conversation_not_ready', 'missing_migration': '036_intelligence_plane',
                                         'message': 'The conversation is not installed on this server yet '
                                                    '(database migration 036 pending). Guided questions still work.'})
    return PostgresConversationStore(_v28_pool)


def _project_context(key: str):
    """Durable build/version state for the supervisor (read-only)."""
    def ctx(_project_id):
        out = {}
        try:
            with _v28_pool.connection() as conn:
                b = conn.execute('SELECT id, status, phase, version_id FROM build_jobs WHERE project_id = %s '
                                 'ORDER BY created_at DESC LIMIT 1', (key,)).fetchone()
                v = conn.execute('SELECT id FROM project_versions WHERE project_id = %s ORDER BY created_at DESC LIMIT 1',
                                 (key,)).fetchone()
                if b:
                    out['latest_build'] = {'build_id': b[0], 'status': b[1], 'phase': b[2]}
                    rows = conn.execute("SELECT t.state, count(*) FROM agent_tasks t JOIN agent_runs r ON r.id = t.run_id "
                                        "WHERE r.subject_kind = 'build' AND r.subject_id = %s "
                                        "AND r.outcome IS DISTINCT FROM 'superseded' GROUP BY t.state", (b[0],)).fetchall()
                    out['task_counts'] = {r[0]: r[1] for r in rows}
                if v:
                    out['latest_version_id'] = v[0]
        except Exception:
            logging.getLogger(__name__).warning('project context unavailable', exc_info=True)
        return out
    return ctx


def _supervisor(key: str, account_id: str | None = None):
    """Paid intake runs only through durable reservations on the worker (Issue #12):
    no model gateway is built on the API host."""
    from .conversation.supervisor import ConversationSupervisor
    reservations = enqueue = None
    redis_url = os.getenv('OMNI_REDIS_URL', '').strip()
    if os.getenv('OMNI_INTAKE_MODEL') == '1' and os.getenv('OMNI_INTAKE_VIA_WORKER') == '1' \
            and _v28_pool is not None and redis_url:
        from .intake.budget import ReservationService
        from .intake.worker_route import rq_enqueue
        reservations, enqueue = ReservationService(_v28_pool), rq_enqueue(redis_url)
    # CEO 2026-10-19: the chat quotes the credits a build costs on THIS plan
    # (pricing.m5_build_terms), not a fixed 60.
    credits = _M5_BUILD_CREDITS
    budget_usd = Decimal(os.getenv('OMNI_EXTERNAL_BUDGET_USD', '0.50') or '0.50')
    credits_from_plan = False
    if account_id is not None:
        from .pricing import m5_build_terms, m5_llm_budget
        try:
            plan = _v28.subscriptions.plan_for(account_id)
            cost_class, credits = m5_build_terms(plan.code)
            budget_usd = m5_llm_budget(plan, cost_class, credits)[0]   # same budget the build will reserve
            credits_from_plan = True
        except Exception:
            logging.getLogger(__name__).warning('intake: plan build terms unavailable for %s; showing defaults',
                                                account_id, exc_info=True)
    admission = None
    if account_id is not None:
        def admission(project_id, row, lang):   # 79: the banner's own check, saving no contract
            from . import discovery as d
            from .build_contract_repository import MemoryBuildContractRepository
            prompt = d.build_prompt(row.brief)[0]                                    # = _brief_prompt
            return _plan_admission(account_id, project_id, prompt, row, MemoryBuildContractRepository(), lang)[0]
    return ConversationSupervisor(briefs=_brief_repo(), store=_conversation_store(), gateway=None,
                                  credits=credits, credits_from_plan=credits_from_plan, context=_project_context(key),
                                  budget_usd=budget_usd,
                                  reservations=reservations, enqueue=enqueue, admission=admission)


def _conversation_message(m: dict) -> dict:
    """One stored message as the customer's screen gets it."""
    return {'id': m.get('id'), 'role': m['role'], 'content': m['content'], 'brief_revision': m['brief_revision'],
            'intent': (m.get('interpretation') or {}).get('intent'),
            'actions': (m.get('interpretation') or {}).get('actions') or [],
            'attachments': (m.get('interpretation') or {}).get('attachments') or [],
            # the owner, 2026-11-26: a bound that applied to this turn, in the customer's words (never silent)
            'notices': (m.get('interpretation') or {}).get('notices') or [],
            'ai_status': _conversation_message_status(m),
            # the owner's led conversation (OMNI_INTAKE_CONVERSATION=owner_led, his account only): the model is the conversation, so the screen shows no mode line
            # ("מצב שאלון מובנה — שיחת AI אינה פעילה כרגע") and no interpreter note for it. That line is chosen from `chat.interpreter` = `_intake_mode`, a pre-check
            # of the environment and the spend, not from what answered (2026-12-17: it said "not active" over a reply the model wrote and was paid for)
            'led': bool((m.get('interpretation') or {}).get('led'))}


def _conversation_view(project_id: str, lang: str | None, turn=None, founder: bool = False) -> dict:
    from .conversation.store import history_page
    store, repo = _conversation_store(), _brief_repo()
    row = repo.latest(project_id)
    # owner 2026-12-06: the whole conversation (text, cards, chips, step titles) is in the language the customer WROTE; the
    # screen follows `language`. An explicit `lang` still wins (an API caller); the screen sends none of its own picker
    from .conversation import language as conversation_language
    lang = conversation_language.of_conversation(store.messages_for(project_id, limit=500), '', lang)
    plan = store.plan_for(project_id, row.fingerprint) if row else None
    from .conversation.supervisor import _plan_view
    # the owner, 2026-11-26: the latest page of the history, with the cursor to the page before it (has_older,
    # before -> GET .../conversation/messages?before=<id>); the flow mark is not a message
    page = history_page(store, project_id, shape=_conversation_message)
    return {
        'language': lang,
        'turn': turn.to_dict(lang, founder) if turn is not None else None,
        'messages': page['messages'],
        'history': {'has_older': page['has_older'], 'before': page['before']},
        'limits': {'message_chars': CONVERSATION_MESSAGE_MAX_CHARS},   # the screen's counter reads this
        'discovery': _discovery_view(row, lang) if row else None,
        'plan': _plan_view(plan['plan'], founder) if plan else None, 'plan_id': plan['id'] if plan else None,
        # what will actually answer the next message (never 'model' just because a switch is on)
        'interpreter': _intake_mode(project_id).mode,
    }


def _intake_mode(project_id: str):
    from .intake import mode as intake_mode

    def spend():
        store = _conversation_store()
        return store.conversation_cost(project_id), store.daily_cost()
    worker_route_available = _v28_pool is not None and bool(os.getenv('OMNI_REDIS_URL', '').strip())
    return intake_mode.resolve_with_spend(spend, worker_route_available=worker_route_available)


def _conversation_message_status(message: dict) -> str:
    """Expose whether an assistant reply used a model, fell back, or needed no model."""
    interpretation = message.get('interpretation') or {}
    lane = (interpretation.get('lane') or {}).get('lane')
    interpreter = str(message.get('interpreter') or '')
    if interpretation.get('limit'):
        return 'limit'           # the conversation stopped at a limit and says so; not "built from fixed rules"
    if interpretation.get('led'):
        # the owner's led conversation: a turn the model could not answer says one true sentence (supervisor._led_failed); it is never labelled "built from fixed rules"
        return 'model' if interpreter.startswith(('model:', 'model+')) else 'led'
    if interpreter.startswith(('model:', 'model+')):
        return 'model'
    if lane in ('standard', 'escalated'):
        return 'fallback'
    return 'not_used'


@app.post('/api/v28/projects/{project_id}/conversation')
def v28_conversation_turn(project_id: str, req: V28ConversationMessage, request: Request) -> dict:
    """One message of the project's single continuous conversation. Routes to
    brief updates, the Chief Architect, feasibility, cost, status or the
    modification offer. Never starts a paid build (approval stays explicit)."""
    from .brief_repository import StaleBrief
    token = _v28_bearer(request)
    try:
        account, key = _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    if req.approve_spec:
        # An approval is an ACTION, not a chat message: it used to ride here with message='' and was refused as
        # empty_message, so the spec was never approved and the build gate stayed closed ("לא ניתן להתחיל בבנייה
        # כרגע"). The app now calls POST .../spec-approval; a client that still sends it here is approved the same way.
        return v28_spec_approval(project_id, V28SpecApproval(brief_fingerprint=req.approve_spec,
                                                             request_key=req.request_key), request)
    if not req.message.strip() and not req.answers and not req.attachment_ids:
        raise HTTPException(422, detail={'error': 'empty_message',
                                         'message': 'The message is empty: write something, choose an answer or attach an image.'})
    attached = []
    if req.attachment_ids:
        from .attachments import AttachmentError, public as _att_public
        try:
            attached = [_att_public(a) for a in _attachments().many(project_id=project_id, account_id=account.id,
                                                                   ids=req.attachment_ids)]
        except AttachmentError as exc:
            raise HTTPException(exc.status, detail={'error': exc.code, 'message': str(exc)}) from exc
    lang = _lang(request) if request.query_params.get('lang') else None
    store = _conversation_store()
    if req.request_key and store.find_reply(project_id, req.request_key):
        return _conversation_view(project_id, lang, founder=_founder(account.id))   # a retried send: no second turn
    if req.brief_revision is not None:
        latest = _brief_repo().latest(project_id)
        if latest is None or latest.revision != req.brief_revision:
            raise HTTPException(409, detail={'error':'brief_stale', 'message':'The request changed in another tab; review the latest plan before applying edits.'})
    try:
        turn = _supervisor(key, account.id).turn(project_id=project_id, account_id=account.id, message=req.message,
                                                 answers=req.answers, request_key=req.request_key, lang=lang,
                                                 attachments=attached)
    except StaleBrief as exc:
        raise HTTPException(409, detail={'error': 'brief_stale', 'message': str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(422, detail={'error': 'invalid_answer', 'message': str(exc)}) from exc
    return _conversation_view(project_id, turn.language, turn, founder=_founder(account.id))


# ---- direction sketches (S6.3): the card in the conversation. Three routes, each starting with _owner(): a sketch id of
# another project or account is the same 404 as an id that never existed. The page route sends its own headers: the app's
# CSP has no inline styles, the library's page carries its own, and `sandbox` (no allow-scripts, no allow-same-origin)
# means the document runs no script, has no origin and cannot read the session or call the API.
class V28SketchCreate(BaseModel):
    brief_revision: int | None = Field(default=None, ge=1)
    # the price in credits the customer was shown for NEW words of a further sketch (the spend approval: a mismatch spends
    # nothing, 409 price_changed); absent, nothing is ever charged
    price_ack: int | None = Field(default=None, ge=0, le=1000)


_SKETCH_PAGE_HEADERS = {
    'Content-Security-Policy': ("default-src 'none'; style-src 'unsafe-inline' https://fonts.googleapis.com; "
                                "font-src https://fonts.gstatic.com; img-src data:; frame-ancestors 'self'; sandbox"),
    'X-Frame-Options': 'SAMEORIGIN', 'Cache-Control': 'private, no-store', 'X-Robots-Tag': 'noindex',
    'Cross-Origin-Resource-Policy': 'same-origin', 'X-Content-Type-Options': 'nosniff'}


def _sketch_store():
    from .direction_sketch.store import SketchStore
    if _v28_pool is None:
        raise HTTPException(503, detail={'error': 'durable_backend_required'})
    return SketchStore(_v28_pool)


def _sketch_reservations():
    """(ReservationService, enqueue) when the intake worker route is configured, else (None, None): the sketch is then
    drawn without words (reason model_route_unavailable), never with a model call that has no reservation."""
    redis_url = os.getenv('OMNI_REDIS_URL', '').strip()
    if os.getenv('OMNI_INTAKE_MODEL') == '1' and os.getenv('OMNI_INTAKE_VIA_WORKER') == '1' \
            and _v28_pool is not None and redis_url:
        from .intake.budget import ReservationService
        from .intake.worker_route import rq_enqueue
        return ReservationService(_v28_pool), rq_enqueue(redis_url)
    return None, None


def _sketch_missing() -> HTTPException:
    return HTTPException(503, detail={'error': 'sketches_not_ready', 'missing_migration': '049_direction_sketches',
                                      'message': 'Direction sketches are not installed on this server yet.'})


@app.post('/api/v28/projects/{project_id}/sketches')
def v28_sketch_create(project_id: str, req: V28SketchCreate, request: Request) -> dict:
    """Make (or return) the sketch of the project's latest brief: its structure at once, its words reserved and queued
    without waiting. Recomputes everything from the latest brief; nothing comes from the client but a revision to check."""
    from .direction_sketch import funding as SF
    from .direction_sketch import service as SK
    from .direction_sketch.store import SketchStoreMissing
    account, key = _owner(project_id, request)
    row = _brief_repo().latest(project_id)
    if row is None:
        raise HTTPException(409, detail={'error': 'not_ready', 'reason': 'no_brief'})
    if req.brief_revision is not None and req.brief_revision != row.revision:
        raise HTTPException(409, detail={'error': 'brief_stale', 'message': 'The request changed; review the latest one.'})
    context = _project_context(key)(project_id)
    reservations, enqueue = _sketch_reservations()
    profile = None
    if reservations is not None:
        from .intake import conversation_agent as agent
        from .providers import venice_gateway as VG
        profile = agent.profile_for_sketch() if VG.selected() else None
    store = _sketch_store()
    try:
        sketch, words = SK.create(store, reservations, enqueue, row, account_id=account.id, project_id=project_id,
                                  has_version=bool(context.get('latest_version_id')),
                                  has_open_build=str((context.get('latest_build') or {}).get('status') or '').lower()
                                  in ('queued', 'running'), venice_profile=profile, price_ack=req.price_ack,
                                  subscriptions=_v28.subscriptions, pool=_v28_pool)
        return {'sketch': SK.view(store, reservations, sketch, subscriptions=_v28.subscriptions, pool=_v28_pool),
                'words': words}
    except SK.NotReady as exc:
        raise HTTPException(409, detail={'error': 'not_ready', 'reason': exc.reason}) from exc
    except SF.PriceChanged as exc:
        raise HTTPException(409, detail={'error': 'price_changed', 'price': SF.price()}) from exc
    except SF.CreditsRefused as exc:
        raise HTTPException(402, detail={'error': 'credits_unavailable', 'reason': exc.reason}) from exc
    except SketchStoreMissing as exc:
        raise _sketch_missing() from exc


def _sketch_of(project_id: str, sketch_id: str, request: Request):
    from .direction_sketch.store import SketchStoreMissing
    account, _key = _owner(project_id, request)
    store = _sketch_store()
    try:
        row = store.get(sketch_id, project_id, account.id) if re.fullmatch(r'skt_[0-9a-f]{24}', sketch_id) else None
    except SketchStoreMissing as exc:
        raise _sketch_missing() from exc
    if row is None:
        raise HTTPException(404, detail={'error': 'sketch_not_found'})
    return store, row


@app.get('/api/v28/projects/{project_id}/sketches/{sketch_id}')
def v28_sketch_get(project_id: str, sketch_id: str, request: Request) -> dict:
    """The sketch's state (a pending sketch is finalised from its reservation, once)."""
    from .direction_sketch import service as SK
    store, row = _sketch_of(project_id, sketch_id, request)
    return {'sketch': SK.view(store, _sketch_reservations()[0], row, subscriptions=_v28.subscriptions, pool=_v28_pool)}


@app.get('/api/v28/projects/{project_id}/sketches/{sketch_id}/page')
def v28_sketch_page(project_id: str, sketch_id: str, request: Request):
    """The sketch's HTML, for the card's sandboxed frame."""
    from .direction_sketch import service as SK
    store, row = _sketch_of(project_id, sketch_id, request)
    return Response(content=SK.page(store, row), media_type='text/html; charset=utf-8', headers=_SKETCH_PAGE_HEADERS)


# ---- publish to a real address (warehouse 131; spec docs/spec/publish-to-a-real-address.md, slice 1, tier A). Three routes,
# each starting with _owner(). OFF unless OMNI_SITE_PUBLISH is on AND the sites domain and the object store are set: then every
# route answers 503 with the names of what is missing (omni_prod/site_publish/config.py), never a pretend success. A failed
# publish is never a 2xx: the body carries the customer's sentence and the status says it failed.
class V28SitePublish(BaseModel):
    version_id: str = Field(min_length=1, max_length=200)
    name: str | None = Field(default=None, max_length=80)


def _site_wiring(project_id: str, request: Request):
    """(account, key, config, objects, store) for an owner's call, or the loud refusal."""
    from .site_publish import config as SC
    from .site_publish.store import SiteStore
    from .project_lifecycle import ProjectLifecycleError
    from .site_publish.words import both
    try:
        account, key = _owner(project_id, request)
    except ProjectLifecycleError as exc:        # a deleted or archived project: a clean answer in the customer's words, never a 500
        gone = 'deleted' in str(exc)
        raise HTTPException(410 if gone else 409, detail={'error': 'project_gone' if gone else 'project_archived',
                                                          **both('project_gone' if gone else 'project_archived')}) from exc
    try:
        conf = SC.load()
        objects = SC.object_store()
    except SC.SitesNotConfigured as exc:
        raise HTTPException(503, detail={'error': 'publishing_not_configured', 'missing': exc.missing, **both('not_configured')}) from exc
    except ValueError as exc:
        raise HTTPException(503, detail={'error': 'publishing_misconfigured', 'message': str(exc)}) from exc
    _require_durable_backend('Publishing')
    return account, key, conf, objects, SiteStore(_v28_pool)


def _site_missing() -> HTTPException:
    return HTTPException(503, detail={'error': 'sites_not_ready', 'missing_migration': '051_published_sites',
                                      'message': 'Publishing is not installed on this server yet.'})


def _site_approved(key: str, version_id: str) -> bool:
    acceptance = PostgresPreviewRepository(_v28_pool).get_acceptance(key, version_id)
    return bool(acceptance and acceptance.get('status') == 'PASS' and acceptance.get('release_eligible') is True)


@app.get('/api/v28/projects/{project_id}/site')
def v28_site_get(project_id: str, request: Request) -> dict:
    from .site_publish import service as SP
    from .site_publish.store import SiteStoreMissing
    account, key, conf, _objects, store = _site_wiring(project_id, request)
    try:
        return SP.state(store=store, config=conf, account_id=account.id, project_id=key)
    except SiteStoreMissing as exc:
        raise _site_missing() from exc


@app.post('/api/v28/projects/{project_id}/site/publish')
def v28_site_publish(project_id: str, req: V28SitePublish, request: Request):
    from .site_publish import service as SP
    from .site_publish.store import SiteStoreMissing
    account, key, conf, objects, store = _site_wiring(project_id, request)
    try:
        outcome = SP.publish(store=store, objects=objects, config=conf, workspace=_v28.engine.workspace,
                             approved=_site_approved, account_id=account.id, project_id=key, owner_project_id=project_id, version_id=req.version_id,
                             name=req.name, idempotency_key=request.headers.get('idempotency-key'))
    except SiteStoreMissing as exc:
        raise _site_missing() from exc
    return JSONResponse(status_code=outcome.status, content=outcome.body())


@app.post('/api/v28/projects/{project_id}/site/unpublish')
def v28_site_unpublish(project_id: str, request: Request):
    from .site_publish import service as SP
    from .site_publish.store import SiteStoreMissing
    account, key, conf, _objects, store = _site_wiring(project_id, request)
    try:
        outcome = SP.unpublish(store=store, config=conf, account_id=account.id, project_id=key)
    except SiteStoreMissing as exc:
        raise _site_missing() from exc
    return JSONResponse(status_code=outcome.status, content=outcome.body())


@app.post('/api/v28/projects/{project_id}/spec-approval')
def v28_spec_approval(project_id: str, req: V28SpecApproval, request: Request) -> dict:
    """Gate 1: approve THIS spec by its fingerprint (its own route, never a chat message). A stale or incomplete spec
    is answered in the conversation by the supervisor (no plan is made); a malformed fingerprint is a 422."""
    from .brief_repository import StaleBrief
    token = _v28_bearer(request)
    try:
        account, key = _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    lang = _lang(request) if request.query_params.get('lang') else None
    store = _conversation_store()
    if req.request_key and store.find_reply(project_id, req.request_key):
        return _conversation_view(project_id, lang, founder=_founder(account.id))   # a retried click: no second approval
    from .window_catalog import CATALOG as _WINDOWS
    unknown = sorted(set(req.windows or {}) - set(_WINDOWS))
    if unknown:   # a window id the catalogue does not know is refused out loud, never dropped
        raise HTTPException(400, detail={'error': 'unknown_window', 'message': f'unknown windows: {unknown}'})
    try:
        turn = _supervisor(key, account.id).approve_spec(project_id=project_id, account_id=account.id,
                                                         brief_fingerprint=req.brief_fingerprint,
                                                         request_key=req.request_key, lang=lang,
                                                         canon_ack=req.canon_ack, windows=req.windows)
    except StaleBrief as exc:
        raise HTTPException(409, detail={'error': 'brief_stale', 'message': str(exc)}) from exc
    return _conversation_view(project_id, turn.language, turn, founder=_founder(account.id))


class V28ProposalEdit(BaseModel):
    """First agent (docs/spec/first-agent.md): one row edit on the structure card; writes only the brief's structure."""
    revision: int = Field(ge=1)
    op: str = Field(pattern=r'^(move_up|move_down|remove|set_detail)$')
    key: str = Field(min_length=1, max_length=40)
    value: str | None = Field(default=None, max_length=400)


class V28ProposalUndo(BaseModel):
    undo: dict


@app.get('/api/v28/projects/{project_id}/proposal')
def v28_proposal_get(project_id: str, request: Request) -> dict:
    """The proposal card: structure and price in one card, reviewed by the editor first (first-agent spec 4, 7)."""
    from .first_agent import proposal
    _discovery_account(request, project_id)
    row = _brief_repo().latest(project_id)
    if row is None:
        raise HTTPException(404, detail={'error': 'no_discovery'})
    return proposal.view(row)


@app.post('/api/v28/projects/{project_id}/proposal/edit')
def v28_proposal_edit(project_id: str, req: V28ProposalEdit, request: Request) -> dict:
    from .brief_repository import StaleBrief
    from .first_agent import brief_slice, proposal
    account = _discovery_account(request, project_id)
    try:
        return proposal.edit(_brief_repo(), project_id=project_id, account_id=account.id, revision=req.revision,
                             op=req.op, key=req.key, value=req.value)
    except (proposal.StaleProposal, StaleBrief) as exc:
        raise HTTPException(409, detail={'error': 'brief_stale', 'message': str(exc)}) from exc
    except (KeyError, ValueError, brief_slice.SliceViolation) as exc:
        raise HTTPException(422, detail={'error': 'invalid_edit', 'message': str(exc)}) from exc
    except LookupError as exc:
        raise HTTPException(404, detail={'error': 'no_discovery'}) from exc


@app.post('/api/v28/projects/{project_id}/proposal/undo')
def v28_proposal_undo(project_id: str, req: V28ProposalUndo, request: Request) -> dict:
    from .brief_repository import StaleBrief
    from .first_agent import brief_slice, proposal
    account = _discovery_account(request, project_id)
    try:
        return proposal.undo(_brief_repo(), project_id=project_id, account_id=account.id, undo=req.undo)
    except StaleBrief as exc:
        raise HTTPException(409, detail={'error': 'brief_stale', 'message': str(exc)}) from exc
    except (KeyError, TypeError, brief_slice.SliceViolation) as exc:
        raise HTTPException(422, detail={'error': 'invalid_undo', 'message': str(exc)}) from exc


@app.get('/api/v28/projects/{project_id}/conversation')
def v28_conversation_get(project_id: str, request: Request) -> dict:
    account = _discovery_account(request, project_id)
    return _conversation_view(project_id, request.query_params.get('lang') and _lang(request), founder=_founder(account.id))


@app.get('/api/v28/projects/{project_id}/conversation/messages')
def v28_conversation_history(project_id: str, request: Request, before: str | None = None, limit: str = '100') -> dict:
    """The owner, 2026-11-26: older messages, a page at a time. `before` is the cursor the last page gave (the oldest id
    it read); the answer carries the next one ('before', 'has_older'). Same owner check as the conversation itself.
    A cursor or a size that is not a whole number is the same 422 invalid_history_page as one out of range."""
    from .conversation.store import history_page
    _discovery_account(request, project_id)
    try:
        cursor = None if before is None else int(before) if re.fullmatch(r'-?\d{1,18}', before) else before
        size = int(limit) if re.fullmatch(r'-?\d{1,6}', limit) else limit
        return history_page(_conversation_store(), project_id, before=cursor, limit=size, shape=_conversation_message)
    except ValueError as exc:
        raise HTTPException(422, detail={'error': 'invalid_history_page', 'message': str(exc)}) from exc


def _turn_call_state(account_id: str, project_id: str, request_key: str) -> str | None:
    from .conversation.progress import latest_call_state
    return latest_call_state(_v28_pool, account_id=account_id, project_id=project_id, request_key=request_key)


@app.get('/api/v28/projects/{project_id}/conversation/progress')
def v28_conversation_progress(project_id: str, request: Request, request_key: str = Query(min_length=1, max_length=80, pattern=r'^[^\x00]+$')) -> dict:
    """The stage of a message that is being answered, for the screen's status line. Read only (conversation/progress.py)."""
    from .conversation.progress import stage
    account = _discovery_account(request, project_id)
    return {'stage': stage(_conversation_store().turn_roles(project_id, request_key),
                           _turn_call_state(account.id, project_id, request_key))}


@app.get('/api/v28/projects/{project_id}/memory')
def v28_project_memory(project_id: str, request: Request) -> dict:
    """Structured project memory: thirteen separate sections from durable tables."""
    token = _v28_bearer(request)
    try:
        _, key = _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    from .conversation.memory import snapshot
    return snapshot(_v28_pool, project_id=project_id, internal_key=key, store=_conversation_store(), briefs=_brief_repo())


def _require_output_family(row, build_contract) -> None:
    """The family the customer approved must be the one the build contract carries to the worker. A game's m5 contract
    keeps a WEB infrastructure profile in `product_family`; the game is in `output_family` (build_contract.py), compiled
    from the approved prompt's own block. A rollout-gated family whose contract does not carry it is refused here, loudly:
    it would be built as a website (warehouse 69 forbids that silent fallback). A contract that carries a gated family the
    approved brief does not classify to is refused too (a hand-made block in the customer's own text)."""
    from .intake import contract as C
    from .intake.families import ROLLOUT_GATED
    try:
        family = C.build(row.brief).product_family
    except C.ContractInvalid:
        return                                   # _bind_execution_plan refuses it as requirements_invalid
    expected = family if family in ROLLOUT_GATED else ''
    carried = getattr(build_contract, 'output_family', '') or ''
    if carried != expected:
        raise HTTPException(409, detail={
            'error': 'output_family_not_carried', 'expected': expected, 'carried': carried,
            'message': 'This kind of product is not built yet: the approved plan does not carry it to the build. '
                       'Nothing was started.'})


def _capability_block_message(findings) -> str:
    """Explain the existing refusal, preserving each named item and its remedy."""
    rows = []
    for finding in findings or []:
        if isinstance(finding, dict):
            item = finding.get('item') or 'Execution plan'
            reason = finding.get('reason') or 'not supported yet'
            action = finding.get('alternative') or 'Edit this requirement or contact support to enable the capability.'
            rows.append(f'{item}: {reason}. Next: {action}')
        else:
            rows.append(f'Execution plan: {finding}. Next: review the requirements or contact support.')
    return 'The build did not start. ' + (' '.join(rows) or 'Review the unsupported requirements or contact support.')


def _bind_execution_plan(project_id: str, brief_fingerprint: str, founder: bool = False, account_id=None,
                        build_contract=None) -> dict | None:
    """At build admission: the Chief Architect's plan for the approved brief,
    gated by feasibility. Deterministic and free; stored once per fingerprint.

    `account_id` is the account the build is for: whether a family is buildable at all can depend on the output rollout
    (families.ROLLOUT_GATED; a game), which is per account. The planner answers with the same rollout A0 uses.
    `build_contract`, when given (the build route), must carry the family the approved brief classifies to
    (_require_output_family); it is checked after the feasibility gate, so a closed rollout answers as main always did."""
    from .intake import contract as C
    from .planning.architect import ChiefArchitect
    from .conversation.store import schema_ready
    row = _brief_repo().latest(project_id)
    if not schema_ready(_v28_pool):
        # 2026-10-28 (Matt): this used to return None -- "build as before Wave A, no plan binding" -- BEFORE the two
        # gates, so a server without migration 036 built with no spec approval at all. Without the conversation tables
        # the approval state cannot be read, and a new project cannot be told from an earlier one: fail closed.
        logging.getLogger(__name__).error('build refused: migration 036 pending, the approval state cannot be read')
        raise HTTPException(409, detail={'error': 'approval_state_unavailable',
                                         'message': 'The approval state cannot be read on this server yet '
                                                    '(database migration 036 pending); no build starts without it.'})
    store = _conversation_store()
    # Two gates (owner 2026-10-26): on a project whose conversation asked for spec approval, a build needs that
    # approval for THIS fingerprint and the plan the verifier accepted. Projects that never saw gate 1, and plans
    # saved before it (no 'spec_gate'), keep the earlier path unchanged.
    from .intake import approval_flow as AF
    messages = store.messages_for(project_id, limit=500)
    two_gate = AF.on_two_gate_flow(messages)
    if row is None or row.fingerprint != brief_fingerprint:
        if two_gate:                                   # never skip the gates on the two-gate flow
            raise HTTPException(409, detail={'error': 'brief_stale',
                                             'message': 'The request changed; approve the current spec.'})
        return None                                    # an earlier project: the earlier path, unchanged
    saved = store.plan_for(project_id, brief_fingerprint)
    if two_gate:
        if not AF.spec_approved(messages, brief_fingerprint):
            raise HTTPException(409, detail={'error': 'spec_not_approved',
                                             'message': 'Approve the spec in the conversation first; no plan is made before that.'})
        # Michael 2026-11-13 (the cafe): an approval made before the customer's stored facts were in the spec, or with
        # a needed fact neither given nor waived, does not admit a build. The conversation shows the spec again.
        stale = AF.spec_invalid_reason(row.brief, messages, brief_fingerprint)
        if stale:
            logging.getLogger(__name__).warning('build refused: %s (project %s)', stale, project_id)
            raise HTTPException(409, detail={'error': 'brief_stale', 'reason': stale,
                                             'message': 'The request changed; approve the current spec.'})
        gate = (saved or {}).get('plan', {}).get(AF.GATE_KEY) if saved else None
        # Founder 2026-10-28: on the two-gate flow a plan WITHOUT the verifier's gate is not verified either.
        if saved is None or gate is None or not gate.get('verification', {}).get('accepted'):
            raise HTTPException(409, detail={'error': 'plan_not_verified',
                                             'message': 'The plan for this spec has not passed the verifier.'})
    if saved is None:
        try:
            contract = C.build(row.brief)
        except C.ContractInvalid as exc:
            raise HTTPException(409, detail={'error': 'requirements_invalid', 'problems': exc.problems}) from exc
        plan = ChiefArchitect().plan(contract,
                                     budget_usd=Decimal(os.getenv('OMNI_EXTERNAL_BUDGET_USD', '0.50') or '0.50'),
                                     status='PROPOSED', account_id=account_id)
        saved = store.save_plan(project_id=project_id, brief_revision=row.revision, brief_fingerprint=brief_fingerprint, plan=plan)
    plan = saved['plan']
    from .intake.families import ROLLOUT_GATED
    if plan.get('product_family') in ROLLOUT_GATED:
        # A saved plan is per fingerprint, not per account or per moment: it was made while the rollout said what it
        # said then. Admission asks again, in BOTH directions: a rollout now closed to this account is main's answer, not
        # the stored one; a rollout opened since is not held back by a stale refusal.
        fresh = ChiefArchitect().plan(C.build(row.brief),
                                      budget_usd=Decimal(os.getenv('OMNI_EXTERNAL_BUDGET_USD', '0.50') or '0.50'),
                                      status='PROPOSED', account_id=account_id)
        if bool(plan.get('executable')) != bool(fresh.get('executable')):
            if two_gate and fresh.get('executable'):
                # the verifier checked the OLD graph (a gap graph); the new one is not verified: the spec is approved again
                raise HTTPException(409, detail={'error': 'plan_stale',
                                                 'message': 'The plan was made before this kind of product was available; '
                                                            'approve the spec again.'})
            plan = fresh
            if fresh.get('executable'):
                saved = store.save_plan(project_id=project_id, brief_revision=row.revision,
                                        brief_fingerprint=brief_fingerprint, plan=fresh)
    if os.getenv('OMNI_FEASIBILITY_GATE', 'enforce') == 'enforce' and not plan.get('executable'):
        blocked = [f for f in plan['feasibility']['findings'] if f['outcome'] not in ('FEASIBLE', 'FEASIBLE_WITH_CONSTRAINTS')]
        findings = blocked or plan.get('graph_problems') or []
        raise HTTPException(409, detail={'error': 'capability_not_feasible', 'outcome': plan['feasibility']['outcome'],
                                         # warehouse 132: each finding carries its words (he, ar, en) with the next action;
                                         # the workspace shows these and never the item or the reason
                                         'findings': FW.attach(findings, founder),
                                         # the platform's English item and reason go to the owner's account only; a
                                         # customer's message is the same customer words, per language
                                         **({'message': _capability_block_message(findings)} if founder else
                                            {'message': FW.reply(findings, 'en'),
                                             'messages': {lang: FW.reply(findings, lang) for lang in FW.LANGS}})})
    if build_contract is not None:
        _require_output_family(row, build_contract)
    return {'plan_id': saved['id'], 'graph': plan['execution_graph'], 'graph_fingerprint': plan['graph_fingerprint'],
            'feasibility': plan['feasibility']['outcome'], 'status': 'APPROVED',
            # G3: the approved criteria travel with the plan; plan-governed builds test against them.
            'acceptance_criteria': plan.get('acceptance_criteria') or [],
            'requirements_fingerprint': plan.get('requirements_fingerprint'),
            # the owner 2026-12-07: the intake contract's difficulty (simple | standard | complex) travels with the plan to the
            # worker, which routes a complex build's code to the strong model (task_policy.build_complexity)
            'complexity': plan.get('complexity')}


@app.get('/api/v28/projects/{project_id}/builds/{build_id}/plan')
def v28_build_plan(project_id: str, build_id: str, request: Request) -> dict:
    """The approved DAG of a build with each task's durable state (customer progress)."""
    token = _v28_bearer(request)
    try:
        _, key = _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    with _v28_pool.connection() as conn:
        job = conn.execute("SELECT evidence_json -> 'execution_plan', status FROM build_jobs WHERE id = %s AND project_id = %s",
                           (build_id, key)).fetchone()
        if job is None:
            raise HTTPException(404, detail={'error': 'build_not_found'})
        rows = conn.execute("SELECT t.evidence ->> 'plan_task', t.agent_key, t.state, t.started_at, t.finished_at, t.evidence, "
                            "t.id, t.verified_by_task, t.cost_usd "
                            "FROM agent_tasks t JOIN agent_runs r ON r.id = t.run_id WHERE r.subject_kind = 'build' "
                            "AND r.subject_id = %s AND r.outcome IS DISTINCT FROM 'superseded' ORDER BY t.created_at",
                            (build_id,)).fetchall()
    binding = job[0] if isinstance(job[0], dict) else None
    states = {r[0]: {'agent': r[1], 'state': r[2], 'started_at': r[3].isoformat() if r[3] else None,
                     'finished_at': r[4].isoformat() if r[4] else None} for r in rows if r[0] and 'again_after' not in r[5]}
    # a build its plan drove (OMNI_PLAN_DRIVEN=owner): per task what it was given and made and what verified it; else nothing
    from .agent_os.recorder import task_report
    proof: dict[str, list] = {}
    if any('verification' in r[5] for r in rows):
        for line in task_report([dict(zip(('agent_key', 'state', 'evidence', 'id', 'verified_by_task', 'cost_usd'),
                                          (r[1], r[2], *r[5:]))) for r in rows]):
            proof.setdefault(line['task'], []).append(line)
    tasks = []
    for t in (binding or {}).get('graph', {}).get('tasks', []):
        live = states.get(t['task_id'], {})
        tasks.append({'task_id': t['task_id'], 'task_type': t['task_type'], 'department': t['department'],
                      'agent': t['responsible_agent'], 'dependencies': t['dependencies'], 'stage': t['stage'],
                      'state': live.get('state', 'NOT_RECORDED'), 'started_at': live.get('started_at'),
                      'finished_at': live.get('finished_at'),
                      **({'evidence': proof[t['task_id']]} if t['task_id'] in proof else {})})
    return {'build_id': build_id, 'build_status': job[1], 'plan_id': (binding or {}).get('plan_id'),
            'bound': binding is not None, 'tasks': tasks}


def _budget_fingerprint(contract, quote, funding: str, credits: int = _M5_BUILD_CREDITS) -> str:
    import hashlib
    basis = f'{contract.contract_fingerprint}|{quote.total_authorized_variable_usd}|{credits}|{funding}'
    return hashlib.sha256(basis.encode()).hexdigest()


def _brief_prompt(project_id: str, revision: int) -> tuple[str, object]:
    from . import discovery as d
    row = _brief_repo().latest(project_id)
    if row is None or row.revision != revision:
        raise HTTPException(409, detail={'error': 'brief_stale', 'message': 'The request changed; review the new summary.'})
    if not row.complete:
        # O10: name what is missing (pending question ids and contradictions), not only that something is.
        raise HTTPException(409, detail={'error': 'brief_incomplete', 'message': 'Some questions are still open.',
                                         **d.missing(row.brief)})
    # the owner, 2026-11-26: the approved decisions are never cut (discovery.build_prompt); a cut of the request, when
    # one is still needed past BUILD_PROMPT_MAX, is said in the prompt, the plan view and the build evidence
    try:
        prompt, _cut = d.build_prompt(row.brief)
    except ValueError as exc:
        raise HTTPException(409, detail={'error': 'request_too_long', 'message': str(exc)}) from exc
    return prompt, row


# The architect's role and data tokens (product_architect._infer_roles / _infer_data_requirements and the
# unified_engine modules), named for the customer. A token missing here is a test failure (test_every_token_is_named).
_ROLE_NAMES = {'admin': ('מנהל המערכת', 'Administrator'), 'manager': ('מנהל', 'Manager'),
               'travel_agent': ('סוכן נסיעות', 'Travel agent'), 'agent': ('סוכן', 'Agent'),
               'customer': ('לקוח', 'Customer'), 'driver': ('נהג', 'Driver'), 'member': ('חבר צוות', 'Team member')}
_DATA_NAMES = {'customers': ('לקוחות', 'Customers'), 'bookings': ('הזמנות ותורים', 'Bookings'),
               'leads': ('לידים', 'Leads'), 'orders': ('הזמנות', 'Orders'), 'products': ('מוצרים', 'Products'),
               'inventory': ('מלאי', 'Inventory'), 'drivers': ('נהגים', 'Drivers'), 'rides': ('נסיעות', 'Rides'),
               'messages': ('הודעות', 'Messages'), 'invoices': ('חשבוניות', 'Invoices'),
               'payments': ('תשלומים', 'Payments'), 'jobs': ('משימות', 'Jobs'), 'team': ('צוות', 'Team'),
               'availability': ('זמינות', 'Availability'), 'providers': ('ספקים', 'Providers'),
               'players': ('שחקנים', 'Players'), 'matches': ('משחקים', 'Matches'), 'progression': ('התקדמות', 'Progression'),
               'users': ('משתמשים', 'Users'), 'items': ('פריטים', 'Items'), 'activity': ('פעילות', 'Activity')}
_CLARIFY_HE = {'clarify-primary-workflow': ('מה הפעולה העסקית העיקרית, ומי ישתמש בה?',
                                          'התשובה משנה את מבנה הנתונים ואת תנאי הקבלה.')}


def _plan_in_customer_language(preview: dict, brief, lang: str) -> None:
    """Every customer-facing line of a brief-bound plan follows the customer's language (2026-10-28: the summary was
    the architect's English build spec -- "M5 managed Web/SaaS contract for: ... Main action: ... Initial content:
    ..." -- and the questions were English). The English build spec stays, for the code generator only."""
    from . import discovery as d
    product = preview.get('product') or {}
    product['technical_summary'] = product.get('summary')
    product['summary'] = d.summary(brief, lang)['goal']
    for key, names in (('user_roles', _ROLE_NAMES), ('data_requirements', _DATA_NAMES)):
        tokens = list(product.get(key) or [])
        product[key + '_keys'] = tokens                      # the machine side keeps the tokens
        product[key] = [names.get(t, (t, t))[0 if lang == 'he' else 1] for t in tokens]
    if lang == 'he':
        for q in preview.get('clarification_questions') or []:
            he = _CLARIFY_HE.get(q.get('id'))
            if he:
                q['question'], q['reason'] = he


def _apply_execution_plan_gate(preview: dict, project_id: str, row, founder: bool = False, account_id=None) -> None:
    """Expose the build-admission gate before showing an approval button.
    Deterministic/free; does not reserve credits or start a build."""
    try:
        _bind_execution_plan(project_id, row.fingerprint, founder, account_id)
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, dict) else {}
        if exc.status_code != 409 or detail.get('error') not in {'capability_not_feasible', 'requirements_invalid',
                                                                 'spec_not_approved', 'plan_not_verified',
                                                                 'approval_state_unavailable', 'brief_stale'}:
            raise
        preview['can_build'] = False
        preview['blockers'].append({'code': detail['error'],
                                    'message': detail.get('message') or 'The approved requirements cannot be built yet. Review the unsupported requirements.',
                                    'findings': detail.get('findings') or [], 'problems': detail.get('problems') or []})


@app.post('/api/v28/projects/{project_id}/approvals')
def v28_build_approval(project_id: str, req: V28ApprovalRequest, request: Request) -> dict:
    """"Approve and start building": binds user, project, brief revision +
    fingerprint, contract + fingerprint and the budget quote for a limited
    time. POST .../builds consumes it exactly once."""
    from .brief_repository import ApprovalError
    account = _discovery_account(request, project_id)
    _, row = _brief_prompt(project_id, req.brief_revision)
    _bind_execution_plan(project_id, row.fingerprint, _founder(account.id), account.id)
    contracts = PostgresBuildContractRepository(_v28_pool)
    try:
        contract = contracts.get(req.build_contract_id, project_id=project_id)
    except (ValueError, KeyError) as exc:
        raise HTTPException(409, detail={'error': 'build_contract_invalid', 'message': 'Request the plan again.'}) from exc
    if row.fingerprint[:16] not in contract.prompt:
        raise HTTPException(409, detail={'error': 'approval_stale', 'message': 'This plan was made for another version of the request.'})
    plan = _v28.subscriptions.plan_for(account.id)
    from .pricing import m5_build_terms
    build_class, build_credits = m5_build_terms(plan.code)   # CEO 2026-10-19
    _, internal_qa = _internal_qa_funding(account.id)
    try:
        inputs = _m5_cost_inputs(contract, tenant_id=account.id, project_id=project_id)
        quote = _m5_build_economics_quote(plan, credits=build_credits, cost_inputs=inputs,
                                          funding='internal_qa' if internal_qa else None, cost_class=build_class,
                                          founder=_founder(account.id))
    except CostQuoteUnknown as exc:
        raise HTTPException(402, detail={'error': 'cost_quote_unknown',
                                         'unpriced': unpriced_capabilities(exc.unknown)}) from exc
    except PermissionError as exc:
        # One code for one meaning (2026-10-30): the same refusal as POST .../builds and the plan preview.
        raise HTTPException(402, detail={'error': 'plan_cannot_authorize_cost', 'message': _PLAN_NOT_INCLUDED}) from exc
    _require_output_family(row, contract)
    try:
        return _brief_repo().create_approval(
            project_id=project_id, account_id=account.id, brief_row=row, build_contract_id=contract.id,
            contract_fingerprint=contract.contract_fingerprint,
            budget_fingerprint=_budget_fingerprint(contract, quote, 'internal_qa' if internal_qa else 'customer_plan',
                                                   credits=build_credits))
    except ApprovalError as exc:
        raise HTTPException(409, detail={'error': exc.code, 'message': str(exc), **exc.details}) from exc

_PLAN_BUSY_TEXT = {'he': 'התוכנית מתעדכנת ברגע זה, נסו שוב בעוד רגע',
                   'en': 'The plan is being updated right now, please try again in a moment',
                   'ar': 'يتم تحديث الخطة الآن، حاول مرة أخرى بعد قليل'}
_PLAN_NOT_INCLUDED = 'This build is not included in your plan. Upgrade your plan to continue.'

def _mark_dismissible(preview: dict, brief, lang: str) -> None:
    """The plan screen's "I did not ask for this" button: which rows may be removed, and what the customer already removed
    (shown with a way back whether or not the planner still finds it, so a mistaken tap is never a trap)."""
    from . import capability_dismissal as CD
    from .build_readiness import display_name
    from .capability_registry import CapabilityRegistry
    rows = preview.get('capabilities') or []
    blocking = CD.blocking(preview)     # what must stay while it works has the button too, while it blocks (the owner, 2026-12-24)
    CD.row_flags(CapabilityRegistry(), rows, CD.dismissed_keys(brief), blocking)
    for r in rows:
        r['name'] = display_name(r['key'], lang)
        if str(r.get('purpose', '')).startswith(CD.DEPENDENCY_PURPOSE):      # the planner's English sentence is never shown to a customer
            r['purpose'] = r['name']
    for g in preview.get('unavailable_requirements') or []:                  # "what has no price yet": words, not the planner's English
        if g.get('key') and not g.get('words'):
            g['purpose'] = display_name(g['key'], lang)
    for i in preview.get('infrastructure') or []:      # 2026-12-24: an infrastructure kind only the request's words asked for has the same button
        i['can_dismiss'] = bool(i.get('required') and CD.releasable(i.get('kind'), blocking))
        i['name'] = display_name(i['kind'], lang)
    preview['dismissed_capabilities'] = [{'key': k, 'name': display_name(k, lang)} for k in CD.dismissed_keys(brief)]


def _plan_admission(account_id: str, project_id: str, prompt: str, brief_row, repository, lang: str) -> tuple[dict, bool, object]:
    """79: the build-admission preview -- quote, plan allowance, infrastructure, execution-plan gate, blocked_reason.
    ONE function for the plan endpoint (saves the contract) and the chat (memory repository, saves nothing), so the
    banner and the chat cannot disagree on whether a build can start."""
    plan = _v28.subscriptions.plan_for(account_id)
    from .pricing import m5_build_terms
    build_class, build_credits = m5_build_terms(plan.code)   # CEO 2026-10-19
    qa_policy, internal_qa = _internal_qa_funding(account_id)

    def economics(contract):
        # Admission parity: the same funding decision and, for internal QA,
        # the same caps as POST .../builds (checked read-only here).
        inputs = _m5_cost_inputs(contract, tenant_id=account_id, project_id=project_id)
        quote = _m5_build_economics_quote(plan, credits=build_credits, cost_inputs=inputs,
                                          funding='internal_qa' if internal_qa else None, cost_class=build_class,
                                          founder=_founder(account_id))
        if internal_qa:
            from .qa_budget import QABudgetDenied, preauthorize_qa_build
            try:
                preauthorize_qa_build(_v28_pool, qa_policy, account_id=account_id,
                                      max_cost_usd=quote.total_authorized_variable_usd)
            except QABudgetDenied as exc:
                logging.getLogger(__name__).info('plan %s: internal QA build would be refused: %s', project_id, exc)
                raise  # Preserve QA budget blocker, not a false customer-plan error.
        return quote

    preview = build_plan_preview(
        architect=ProductArchitect(account_id=account_id), repository=repository, project_id=project_id, prompt=prompt,
        economics=economics,
        authorize_quote=None if internal_qa else lambda quote: _v28.subscriptions.authorize(
            user_id=account_id, cost_class=build_class, credits=build_credits,
            estimated_provider_cost_usd=quote.total_authorized_variable_usd),
        durable_backend=_async_build_mode(),
        infrastructure_readiness=managed_web_saas_readiness(), image_readiness=image_provider_readiness(),
    )
    if brief_row is not None:
        _apply_execution_plan_gate(preview, project_id, brief_row, _founder(account_id), account_id)
        _plan_in_customer_language(preview, brief_row.brief, lang)
        preview['brief_fingerprint'] = brief_row.fingerprint   # the spec the approval button approves
        _mark_dismissible(preview, brief_row.brief, lang)
    from .build_readiness import primary_blocker
    preview['blocked_reason'] = primary_blocker(preview, lang)
    return preview, internal_qa, qa_policy


@app.post('/api/v28/projects/{project_id}/build-contracts')
def v28_build_contract_preview(project_id: str, req: V28PlanRequest, request: Request) -> dict:
    """M5-UX01 plan + quote step: compiles and saves the next Build Contract
    revision and reports capabilities, infrastructure readiness, the
    conservative cost authorization and blockers. No credits are reserved and
    no provider is called; POST .../builds with build_contract_id starts work."""
    # 2026-10-30: the same durable-backend requirement as POST .../builds, checked first, so a server that cannot
    # build refuses the plan with the build's own reason instead of offering a plan the build then 503s.
    _require_durable_backend('Durable async build')
    token = _v28_bearer(request)
    try:
        account, _ = _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    repository = PostgresBuildContractRepository(_v28_pool) if _v28_pool is not None else _memory_build_contracts
    prompt = req.prompt
    brief_row = None
    if req.brief_revision is not None:
        prompt, brief_row = _brief_prompt(project_id, req.brief_revision)
    from .pricing import m5_build_terms
    build_credits = m5_build_terms(_v28.subscriptions.plan_for(account.id).code)[1]
    try:
        preview, internal_qa, qa_policy = _plan_admission(account.id, project_id, prompt, brief_row, repository,
                                                          _lang(request))
    except PlanBusy as exc:
        # 2026-12-21: two overlapping plan requests for one project -- the loser is told to retry, not given a 500
        raise HTTPException(409, detail={'error': 'plan_busy', 'message': _PLAN_BUSY_TEXT[_lang(request)]}) from exc
    # Customer-facing cost terms only (decision 2026-10-07 #29): credits, never provider cost.
    preview['credits_required'] = build_credits
    preview['brief_revision'] = req.brief_revision
    preview['allowance'] = _v28.subscription(token=token)
    if brief_row is not None:
        # the owner, 2026-11-26: a request too long for the build prompt is cut at its start, never silently -- the
        # plan view returns it in the customer's words (discovery.build_prompt): recorded and returned by the API, on
        # screen once the apps bundle shows plan.request_cut
        from . import discovery as _d
        cut = _d.request_cut_of(prompt)
        preview['request_cut'] = {**cut, 'message': _d.request_cut_message(cut, _lang(request))} if cut else None
    if internal_qa:
        # Founder-only prototype diagnostics. Advisory information only: the
        # live reserve transaction RECHECKS this budget under a DB lock.
        from .qa_budget import qa_used_usd
        with _v28_pool.connection() as conn:
            with conn.cursor() as cur:
                qa_used = qa_used_usd(cur, qa_policy.since)
        preview['prototype_qa_budget'] = {
            'mode': 'INTERNAL_QA', 'total_usd': str(qa_policy.total_usd),
            'used_usd': str(qa_used),
            'remaining_usd': str(max(Decimal('0'), qa_policy.total_usd - qa_used)),
            'per_build_max_usd': str(qa_policy.build_max_usd),
            'balance_is_provider_reported': False,
        }
    return preview

@app.post('/api/v28/projects/{project_id}/capability-dismissals')
def v28_capability_dismissal(project_id: str, req: V28CapabilityDismissal, request: Request) -> dict:
    """"I did not ask for this" (owner approval 2026-12-21): removes one capability the planner added from the request, or
    brings it back. The decision is the customer's and is kept in the brief (the next revision; no schema change), so every
    later plan, edit and reload reads it; the planner stays the one place that decides what exists (it reads the dismissal
    before its dependency closure). Returns the plan recomputed by the same code as POST .../build-contracts, so the price
    and the blocks are the existing ones. Only a capability capability_dismissal.DECISIONS allows; anything else is refused
    out loud. Free and deterministic: no provider, no credit."""
    from . import capability_dismissal as CD
    from .brief_repository import StaleBrief
    from .capability_registry import CapabilityRegistry
    token = _v28_bearer(request)
    try:
        account, _ = _v28.resolve_project_key(token=token, project_id=project_id)      # the project is the caller's, or 403
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    lang = _lang(request)

    def refuse(status: int, code: str, **detail):
        return HTTPException(status, detail={'error': code, 'message': CD.message(code, lang), **detail})
    def allowed(blocking=()):
        try:
            CD.require_dismissible(req.key, blocking)
        except CD.DismissalError as exc:
            raise refuse(422 if exc.code == 'unknown_capability' else 409, exc.code, **exc.detail) from exc
    if not CD.recorded(req.key):                            # unknown, or not a feature: refused before anything is read
        allowed()
    repo = _brief_repo()
    current = repo.latest(project_id)
    if current is None:
        raise HTTPException(404, detail={'error': 'no_discovery'})
    if current.revision != req.brief_revision:
        raise refuse(409, 'brief_stale', revision=current.revision)
    if not current.complete:                                # no summary yet, so no plan: the revision does not rise
        raise refuse(409, 'brief_incomplete')
    dismissed = CD.dismissed_keys(current.brief)
    row = current

    def keys_of(brief_row) -> list[str]:                    # the planner's answer, or a clean 409 (nothing is saved yet)
        try:
            return _dismissal_plan_keys(brief_row)
        except HTTPException:
            raise
        except Exception:
            logging.getLogger(__name__).warning('dismissal: the plan could not be compiled for %s', project_id, exc_info=True)
            raise refuse(409, 'plan_refresh_failed') from None
    if req.action == 'restore':
        if req.key not in dismissed:
            raise refuse(409, 'not_dismissed')
        candidate = CD.with_dismissed(current.brief, [k for k in dismissed if k != req.key])
        keys_of(BriefRowLike(current, candidate))           # compiled BEFORE it is saved
    elif req.key in dismissed:
        candidate = None                                    # already removed: the same answer again, no new revision
    else:
        # Is it in the plan, and would removing it take it out? (the planner, not a list of ours, answers)
        blocking = ()
        if not CD.dismissible(req.key):                     # it must stay while it works: it may go only while it blocks this very plan
            try:
                now = v28_build_contract_preview(project_id, V28PlanRequest(prompt=current.brief.prompt, brief_revision=current.revision), request)
            except Exception:
                logging.getLogger(__name__).warning('dismissal: the plan could not be read for %s', project_id, exc_info=True)
                raise refuse(409, 'plan_refresh_failed', revision=current.revision) from None
            blocking = CD.blocking(now)
            allowed(blocking)
        plan_now = keys_of(current)
        if req.key not in plan_now:
            raise refuse(409, 'capability_not_in_plan')
        needed_by = CD.dependents_in(CapabilityRegistry(), plan_now, req.key)
        if needed_by:
            raise refuse(409, 'capability_still_needed', needed_by=needed_by)
        candidate = CD.with_dismissed(current.brief, dismissed + [req.key], blocking=blocking)
        built_in = req.key in CD.INFRASTRUCTURE and req.key in CD.WHEN_BLOCKING      # released, it is replaced by the one we do build: it stays as a row
        if req.key in keys_of(BriefRowLike(current, candidate)) and not built_in:
            raise refuse(409, 'capability_still_needed', needed_by=[])
    if candidate is not None:
        try:
            row = repo.save(project_id=project_id, account_id=account.id, brief=candidate, expected_revision=current.revision)
        except StaleBrief as exc:
            raise refuse(409, 'brief_stale') from exc
    try:
        view = v28_build_contract_preview(project_id, V28PlanRequest(prompt=row.brief.prompt, brief_revision=row.revision), request)
    except HTTPException as exc:
        busy = isinstance(exc.detail, dict) and exc.detail.get('error') == 'plan_busy'
        if not busy:
            raise
        raise refuse(409, 'plan_refresh_failed', revision=row.revision) from None    # saved, the plan is busy: the screen refreshes itself
    except Exception:       # saved, but the plan could not be recomputed: never a bare 500, the screen refreshes itself
        logging.getLogger(__name__).warning('dismissal: the plan could not be recomputed for %s', project_id, exc_info=True)
        raise refuse(409, 'plan_refresh_failed', revision=row.revision) from None
    from .build_readiness import display_name
    view['dismissal'] = {'action': req.action, 'key': req.key, 'name': display_name(req.key, lang)}   # what the screen says happened
    return view


class BriefRowLike:
    """A brief row's prompt source for a revision that is not saved yet (the dismissal check)."""
    def __init__(self, row, brief):
        self.brief, self.revision, self.complete = brief, row.revision + 1, row.complete


def _dismissal_plan_keys(row) -> list[str]:
    """The capability keys and the infrastructure kinds the planner finds for this brief, exactly as the plan screen compiles it."""
    from . import discovery as d
    try:
        prompt = d.build_prompt(row.brief)[0]
    except ValueError as exc:
        raise HTTPException(409, detail={'error': 'request_too_long', 'message': str(exc)}) from exc
    contract = ProductArchitect().compile(prompt, project_id='dismissal-check', contract_version=1)
    return [r.key for r in contract.capability_plan.requirements] + [r.kind for r in contract.infrastructure]


@app.post('/api/v28/projects/{project_id}/builds')
def v28_build_async(project_id: str, req: V27BuildRequest, request: Request) -> dict:
    """Async durable build pipeline (M1 Revision 2, P0-1)."""
    try:
        caller_idempotency_key = validate_key(req.idempotency_key) if req.idempotency_key else None
    except ValueError as exc:
        raise HTTPException(422, detail={'error': 'invalid_idempotency_key'}) from exc
    # Also requires the durable workspace: the worker commits the version in
    # its own process, which the API can only read back if storage is shared.
    _require_durable_backend('Durable async build')

    token = _v28_bearer(request)
    try:
        account, key = _v28.resolve_project_key(token=token, project_id=project_id)
        # 2026-11-09: a second build of the same project was accepted while the first was still running (the screen
        # had lost the first after a reload) and spent another $1.76. One active build per project: the caller gets
        # the active build back (200, same shape as the latest-build route) instead of a new one.
        if _v28_pool:
            active = PostgresBuildRepository(_v28_pool).latest_for_project(key)
            if active and active.get('status') in ('queued', 'running'):
                return {'build_id': active['build_id'], 'status': active['status'], 'duplicate': True,
                        'already_active': True}
        contracts = PostgresBuildContractRepository(_v28_pool)
        try:
            build_contract = _m5_resolve_build_contract(
                repository=contracts, architect=ProductArchitect(account_id=account.id), project_id=project_id,
                prompt=req.prompt, requested_contract_id=req.build_contract_id,
            )
        except M5BuildContractBlocked as exc:
            raise HTTPException(409, detail={
                "error": "material_clarification_required",
                "build_contract_id": exc.contract.id,
                "contract_version": exc.contract.contract_version,
                "unresolved_questions": [q.to_dict() for q in exc.contract.unresolved_questions],
            }) from exc
        _require_photo_answer(build_contract.prompt, project_id=project_id, account_id=account.id, build_contract=build_contract)
        plan = _v28.subscriptions.plan_for(account.id)
        from .pricing import m5_build_terms
        # CEO 2026-10-19: a build is reserved, budgeted and charged by its
        # plan's class (pricing.M5_BUILD_COST_CLASS / M5_CLASS_BUILD_CREDITS /
        # m5_class_llm_cap), so reserve() never refuses a legitimate build and
        # the tiers differ in real model spend, not only in the label.
        cost_class, credits = m5_build_terms(plan.code)
        from .qa_budget import QABudgetDenied, authorize_qa_build
        # Explicit INTERNAL_QA entitlement bound to the account id (migration
        # 029), decided exactly as in the plan view; re-verified under lock
        # inside the reservation transaction.
        qa_policy, internal_qa = _internal_qa_funding(account.id)
        try:
            cost_inputs = _m5_cost_inputs(build_contract, tenant_id=account.id, project_id=project_id)
            economics_quote, cost_components = _m5_build_economics_quote(
                plan, credits=credits, cost_inputs=cost_inputs, with_components=True,
                funding='internal_qa' if internal_qa else None, cost_class=cost_class,
                founder=_founder(account.id))
        except CostQuoteUnknown as exc:
            logging.getLogger(__name__).info('build %s: cost quote unknown: %s', project_id, list(exc.unknown))
            raise HTTPException(402, detail={'error': 'cost_quote_unknown',
                                             'unpriced': unpriced_capabilities(exc.unknown)}) from exc
        except PermissionError as exc:
            logging.getLogger(__name__).info('build %s: not authorized by plan economics: %s', project_id, exc)
            raise HTTPException(402, detail={'error': 'plan_cannot_authorize_cost', 'message': _PLAN_NOT_INCLUDED}) from exc
        # M5 remediation: one durable reservation of the FULL conservative total
        # (LLM + required capabilities + generated-app infra + platform infra +
        # retry) before anything is enqueued. No later separate reservation.
        provider_reservation_usd = economics_quote.total_authorized_variable_usd
        economics_evidence = {**economics_quote.to_dict(), 'components': cost_components}

        build_id = f"bld_{uuid.uuid4().hex}"
        brand_visible = _v28._project_brand_visible.get(key)
        white_label = _v28._project_white_label.get(key)
        # DEVIATION: the pasted patch passed raw RightsEvidence objects here,
        # which are not JSON-serializable (only .to_dict() is); serialized
        # explicitly instead so build_requests.rights_evidence actually writes.
        rights_evidence = [e.to_dict() for e in _v28._rights_evidence.get(key, [])]

        funding_source = 'internal_qa' if internal_qa else 'customer_plan'
        funding_policy = None
        if internal_qa:
            funding_policy = {
                'since': str(qa_policy.since),
                'total_usd': str(qa_policy.total_usd),
                'build_max_usd': str(qa_policy.build_max_usd),
            }
        request_fp = quote_fp = None
        if caller_idempotency_key:
            # Approval IDs are one-use authorization tokens, not build identity;
            # a retry can obtain a fresh approval while replaying the same quote.
            request_fp, quote_fp, quote_fp_version = _m5_build_idempotency_fingerprints(
                account_id=account.id, internal_project_id=key, public_project_id=project_id,
                prompt=req.prompt, target_markets=req.target_markets,
                contract_id=build_contract.id, contract_fingerprint=build_contract.contract_fingerprint,
                economics_quote=economics_evidence, cost_class=cost_class.value, credits=credits,
                plan_code=plan.code.value, funding_source=funding_source, funding_policy=funding_policy,
                rights_evidence=rights_evidence, branding_visible=brand_visible, white_label_name=white_label,
                resume_from_build_id=req.resume_from_build_id,
            )
        jobs = PostgresBuildRepository(_v28_pool)

        existing = None
        plan_binding = None
        try:
            with _v28_pool.connection() as conn:
                with conn.transaction():
                    with conn.cursor() as cur:
                        _hold_project(cur, account.id, project_id)   # no new build for a project deleted meanwhile
                        if caller_idempotency_key:
                            try:
                                claimed, replay = jobs.claim_build_request_idempotency(
                                    cur, account_id=account.id, internal_project_id=key,
                                    idempotency_key=caller_idempotency_key, request_fingerprint=request_fp,
                                    quote_fingerprint=quote_fp,
                                    quote_fingerprint_version=quote_fp_version, build_id=build_id,
                                )
                            except ValueError as exc:
                                raise HTTPException(409, detail={
                                    'error': 'idempotency_conflict',
                                    'message': 'This idempotency key was already used for a different build request or quote.',
                                }) from exc
                            if not claimed:
                                existing = replay
                                raise _DuplicateApproval()
                        existing = jobs.claim_contract_build(cur, internal_project_id=key,
                                                             build_contract_id=build_contract.id)
                        if existing is not None:
                            # Same approved plan already building or built: no
                            # second build, no second reservation.
                            raise _DuplicateApproval()
                        resume_checkpoint = None
                        if req.resume_from_build_id:
                            try:
                                resume_checkpoint = jobs.resume_checkpoint(
                                    cur, build_id=req.resume_from_build_id, user_id=account.id,
                                    internal_project_id=key, public_project_id=project_id,
                                    build_contract_id=build_contract.id,
                                    contract_fingerprint=build_contract.contract_fingerprint)
                            except ValueError as exc:
                                raise HTTPException(409, detail={
                                    'error': 'resume_checkpoint_unavailable',
                                    'message': 'The saved step cannot be continued. Review the current plan before starting a new build.',
                                }) from exc
                        if req.approval_id:
                            from .brief_repository import ApprovalError, PostgresBriefRepository
                            try:
                                economics_evidence['approval'] = PostgresBriefRepository(_v28_pool).consume(
                                    cur, approval_id=req.approval_id, project_id=project_id, account_id=account.id,
                                    build_contract_id=build_contract.id, contract_fingerprint=build_contract.contract_fingerprint,
                                    budget_fingerprint=_budget_fingerprint(
                                        build_contract, economics_quote, 'internal_qa' if internal_qa else 'customer_plan',
                                        credits=credits),
                                    build_id=build_id)
                            except ApprovalError as exc:
                                raise HTTPException(409, detail={'error': exc.code, 'message': str(exc), **exc.details}) from exc
                            # Wave A: the approved brief's execution plan is bound to the build;
                            # an infeasible plan refuses the build (rolls back this transaction).
                            plan_binding = _bind_execution_plan(project_id, economics_evidence['approval'].get('brief_fingerprint'),
                                                                _founder(account.id), account.id, build_contract)
                        else:
                            # Durable paid builds always require a consumed approval.
                            # OMNI_REQUIRE_APPROVAL=0 remains available for legacy
                            # test-only routes, never for the async paid admission.
                            raise HTTPException(409, detail={'error': 'approval_required',
                                                             'message': 'Approve the summary and plan first.'})
                        # DEVIATION: reserve() now takes project_id=key (see
                        # subscription_store.py) so credit_reservations.project_id
                        # is never the literal placeholder 'UNKNOWN'.
                        if internal_qa:
                            try:
                                economics_evidence['funding'] = authorize_qa_build(
                                    cur, qa_policy, account_id=account.id, max_cost_usd=provider_reservation_usd)
                            except QABudgetDenied as exc:
                                logging.getLogger(__name__).warning('internal QA build refused: %s', exc)
                                raise HTTPException(402, detail={
                                    'error': 'qa_budget_denied',
                                    # Only scoped QA spend/cap reason, no account/token data.
                                    'message': str(exc)[:300],
                                }) from exc
                        else:
                            economics_evidence['funding'] = {'funding_source': 'customer_plan', 'plan': plan.code.value}
                        decision = _v28.subscriptions.reserve(
                            cur, build_id=build_id, user_id=account.id, project_id=key,
                            cost_class=cost_class.value, credits=credits,
                            estimated_provider_cost_usd=provider_reservation_usd,
                            **({'internal_qa': True} if internal_qa else {}),
                        )
                        if not decision.allowed:
                            if decision.reason == 'cost class not included in plan':
                                raise HTTPException(402, detail={
                                    'error': 'plan_cannot_authorize_cost',
                                    'message': _PLAN_NOT_INCLUDED,
                                })
                            raise HTTPException(402, detail={
                                'error': 'build_allowance_exhausted',
                                'message': 'Your budget or credits have run out. '
                                           'Add credits or build a smaller project.',
                            })

                        jobs.create_request(
                            cur, build_id=build_id, user_id=account.id, internal_project_id=key,
                            prompt=build_contract.prompt, target_markets=tuple(req.target_markets),
                            branding_visible=brand_visible, white_label_name=white_label,
                            rights_evidence=rights_evidence, public_project_id=project_id,
                            build_contract_id=build_contract.id,
                        )
                        job_evidence = {'economics_quote': economics_evidence, 'build_contract': {'id': build_contract.id, 'fingerprint': build_contract.contract_fingerprint, 'binding': 'BOUND'},
                                        'environment': _build_environment()}   # 72 cond. 2: a report tells environment from product
                        if resume_checkpoint is not None:
                            job_evidence['resume_from'] = {
                                'build_id': req.resume_from_build_id,
                                'checkpoint': resume_checkpoint,
                            }
                        if plan_binding is not None:
                            job_evidence['execution_plan'] = plan_binding
                        jobs.create_with_cursor(
                            cur, build_id=build_id, project_id=key, version_id="pending",
                            evidence_json=job_evidence,
                            estimated_provider_cost_usd=economics_quote.total_authorized_variable_usd,
                        )
                        jobs.create_outbox(cur, build_id=build_id)
                        if preview_build_queue.uses_table_queue():       # warehouse 82: a Preview's queue is a table
                            preview_build_queue.enqueue(cur, build_id)
        except _DuplicateApproval:
            return JSONResponse(status_code=200, content={
                "status": existing[1], "build_id": existing[0], "duplicate": True,
                "build_contract_id": build_contract.id,
                "build_contract_fingerprint": build_contract.contract_fingerprint,
            })

        if preview_build_queue.uses_table_queue():
            # Warehouse 82 (the owner 2026-11-29): the row is committed with the build; omni_prod.preview_queue_worker runs it.
            return JSONResponse(status_code=202, content={
                "status": "queued", "build_id": build_id, "dispatch": "table", "environment": "preview",
                "build_contract_id": build_contract.id,
                "build_contract_fingerprint": build_contract.contract_fingerprint,
                "credits": decision.credits,
            })

        if _preview_without_build_queue():
            # 72 part 2 (Michael 2026-11-11): a Preview has no build queue (no OMNI_REDIS_URL; its own database since
            # #313). The build would wait forever. It is closed now -- as an ENVIRONMENT outcome, never a product
            # failure -- and its credits go back. Warehouse 82: a table queue + worker per Preview makes it run.
            _close_preview_build(jobs, build_id)
            return JSONResponse(status_code=202, content={
                "status": "failed", "build_id": build_id, "dispatch": PREVIEW_NO_BUILD_QUEUE,
                "error_code": PREVIEW_NO_BUILD_QUEUE, "environment": "preview",
                "build_contract_id": build_contract.id,
                "build_contract_fingerprint": build_contract.contract_fingerprint,
                "credits": 0,
            })
        redis_url = os.getenv('OMNI_REDIS_URL', 'redis://127.0.0.1:6379/0')
        try:
            _enqueue_build(redis_url, build_id, account.id)
            jobs.mark_outbox_enqueued(build_id)
            dispatch = "enqueued"
        except Exception:
            # The build, its reservation and its outbox row are already
            # committed. Failing the request here would tell the client the
            # build was rejected when it was in fact accepted; the outbox
            # relay re-dispatches rows with enqueued_at IS NULL.
            dispatch = "deferred"

        return JSONResponse(status_code=202, content={
            "status": "queued", "build_id": build_id, "dispatch": dispatch,
            "build_contract_id": build_contract.id,
            "build_contract_fingerprint": build_contract.contract_fingerprint,
            "credits": decision.credits,
        })
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc

PREVIEW_NO_BUILD_QUEUE = 'preview_no_build_queue'


def _build_environment() -> str:
    return os.getenv('VERCEL_ENV') or os.getenv('OMNI_ENV') or 'development'


def _preview_without_build_queue() -> bool:
    """72 part 2: a Vercel Preview with no queue of its own. OMNI_REDIS_URL is Production-only."""
    return os.getenv('VERCEL_ENV') == 'preview' and not os.getenv('OMNI_REDIS_URL', '').strip()


def _close_preview_build(jobs, build_id: str) -> None:
    """QUEUED -> FAILED with the environment code and the environment's words; the reservation is released."""
    from .models import BuildStatus
    log = logging.getLogger(__name__)
    try:
        jobs.transition(build_id=build_id, expected=BuildStatus.QUEUED, target=BuildStatus.FAILED,
                        error_code=PREVIEW_NO_BUILD_QUEUE,
                        error_message='Preview environment has no build queue: the build did not run '
                                      '(environment, not a product failure).')
    except Exception:
        log.error('build %s: could not close the preview build', build_id, exc_info=True)
    try:
        _v28.subscriptions.release(build_id=build_id)
    except Exception:
        log.error('build %s: preview build credits not released', build_id, exc_info=True)


@app.get('/api/v28/projects/{project_id}/builds/latest')
def v28_build_latest(project_id: str, request: Request) -> dict:
    """The project's newest build, so a reloaded workspace can show a build
    that is still running (and offer to stop it). Declared before the
    {build_id} route so 'latest' is not read as an id."""
    token = _v28_bearer(request)
    try:
        _, key = _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    if not _v28_pool:
        raise HTTPException(503, "Durable build status requires OMNI_CREATOR_PERSISTENCE=postgres")
    latest = PostgresBuildRepository(_v28_pool).latest_for_project(key)
    return {'build': latest}


@app.get('/api/v28/projects/{project_id}/builds/{build_id}')
def v28_build_status(project_id: str, build_id: str, request: Request) -> dict:
    token = _v28_bearer(request)
    try:
        _, key = _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc

    if not _v28_pool:
        raise HTTPException(503, "Durable build status requires OMNI_CREATOR_PERSISTENCE=postgres")

    from .build_checkpoint import continue_from
    jobs = PostgresBuildRepository(_v28_pool)
    try:
        # Enforces isolation: internal_project_id bounds the build_id lookup.
        details = jobs.get_details(build_id, internal_project_id=key)
        # build_jobs.status is stored lowercase (models.BuildStatus); modification_requests.status is uppercase.
        if details.status == 'queued':
            idle_gate.note_waiting(os.getenv('OMNI_REDIS_URL', '').strip())
        return {
            "build_id": build_id,
            "status": details.status,
            "phase": details.phase,
            "message": details.message,
            "error_message": details.error_message,
            "repair_rounds": details.repair_rounds,
            "result_version_id": details.result_version_id,
            "artifact_key": details.artifact_key,
            "error_code": details.error_code,
            "evidence": strip_internal_economics(details.evidence),
            # the save point the build screen's "try again" continues from, the same one as the chat's button (None: nothing to continue)
            "resume_from_build_id": continue_from(details.evidence, build_id=build_id, status=details.status, error_code=details.error_code),
            # warehouse 124: the screenshots a customer took of this build, both images and the five lines of each round
            "screenshots": _build_screenshots(project_id, build_id),
            # 2026-11-15: jobs ahead of a queued build on the single worker (a count only); None once it runs
            "queue_ahead": jobs.queue_ahead(build_id, internal_project_id=key) if details.status == 'queued' else None,
        }
    except KeyError:
        raise HTTPException(404, "Build not found or access denied")

@app.post('/api/v28/projects/{project_id}/builds/{build_id}/cancel')
def v28_build_cancel(project_id: str, build_id: str, request: Request) -> dict:
    """Directive 2026-10-09 §10: the owner stops a build. A queued build is
    cancelled at once and its reservation released; a running build stops at
    its next step (before the next model call or test run) and is charged only
    for what it already used."""
    token = _v28_bearer(request)
    try:
        account, key = _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    if not _v28_pool:
        raise HTTPException(503, "Durable build status requires OMNI_CREATOR_PERSISTENCE=postgres")
    jobs = PostgresBuildRepository(_v28_pool)
    try:
        outcome = jobs.request_cancel(build_id, key, requested_by=str(account.id))
    except KeyError:
        raise HTTPException(404, "Build not found or access denied")
    if outcome == 'cancelled':
        # Idempotent: a no-op unless the reservation is still RESERVED.
        _v28.subscriptions.release(build_id=build_id)
    return {'build_id': build_id, 'outcome': outcome}


@app.get('/api/v28/projects/{project_id}/builds/{build_id}/events')
def v28_build_events(project_id: str, build_id: str, request: Request, after: int = 0) -> dict:
    """Directive 2026-10-09 §12: the live log of a build (customer language)."""
    token = _v28_bearer(request)
    try:
        _, key = _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    if not _v28_pool:
        raise HTTPException(503, "Durable build status requires OMNI_CREATOR_PERSISTENCE=postgres")
    try:
        events = PostgresBuildRepository(_v28_pool).events(build_id, key, after=max(0, int(after)))
    except KeyError:
        raise HTTPException(404, "Build not found or access denied")
    return {'build_id': build_id, 'events': events}

#
# M3 Revision 2: real running preview (separate lifecycle from the build sandbox).
#
# The API never talks to a Docker daemon: it validates, records durable state
# and enqueues. Containers are started, probed and removed by workers, which
# may be on other hosts (see worker_tasks.py / queueing.preview_host_queue).
#

# the owner, 2026-11-26: a day, not an hour (preview_repository.DEFAULT_TTL_SECONDS says what one preview holds)
_PREVIEW_TTL_SECONDS = int(os.getenv('OMNI_PREVIEW_TTL_SECONDS', str(_PREVIEW_DEFAULT_TTL)))

def _preview_public_view(preview: dict, public_project_id: str, acceptance: dict | None = None) -> dict:
    # Internal routing/runtime fields (container id, worker host/port, host
    # workdir, internal tenant key) stay server-side.
    return {
        'id': preview['id'], 'project_id': public_project_id, 'version_id': preview['version_id'],
        'status': preview['status'], 'preview_url': preview['preview_url'],
        'error_message': preview['error_message'], 'created_at': preview['created_at'],
        'expires_at': preview['expires_at'], 'stopped_at': preview.get('stopped_at'),
        'acceptance_status': acceptance.get('status') if acceptance else 'NOT_CONFIGURED',
        'release_eligible': bool(preview['status'] == 'RUNNING' and acceptance
                                 and acceptance.get('status') == 'PASS'
                                 and acceptance.get('release_eligible') is True),
        'acceptance_summary': acceptance.get('summary') if acceptance else None,
        # Directive 2026-10-09 §13: 'temporary' data is lost when the preview stops.
        'data_storage': preview.get('data_storage') or 'temporary',
        # Autonomous completion §4: PRIVATE unless the owner shared it.
        'access_mode': preview.get('access_mode') or 'PRIVATE',
        'logs': None, 'logs_available': False,
        'logs_note': ('Live log streaming needs a distributed logging pipeline (worker -> log store) and is not '
                      'implemented; the API does not reach into worker Docker daemons. Startup/health-probe '
                      'failures include the container log tail in error_message.'),
    }

def _preview_key(project_id: str, request: Request) -> str:
    token = _v28_bearer(request)
    try:
        _, key = _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    return key

@app.post('/api/v28/projects/{project_id}/versions/{version_id}/previews')
def v28_preview_launch(project_id: str, version_id: str, request: Request) -> dict:
    # 2026-11-09, first READY build (bld_56f74e0c): every launch answered 500 and Vercel kept only the first line
    # ("Exception in ASGI application"), so nobody could see why. Unexpected errors are now logged on ONE line
    # with their type and location, and the caller gets a 503 naming the failing step instead of a bare 500.
    try:
        return _v28_preview_launch(project_id, version_id, request)
    except HTTPException:
        raise
    except Exception as exc:
        if isinstance(exc, ProjectLifecycleError) and 'deleted' in str(exc):
            raise                                   # a deleted project: the 410 handler answers, not this 503
        import traceback
        frames = traceback.extract_tb(exc.__traceback__)[-4:]
        where = ' <- '.join(f'{os.path.basename(f.filename)}:{f.lineno}:{f.name}' for f in reversed(frames))
        print(f'preview_launch_failed type={type(exc).__name__} at={where} msg={str(exc)[:300]!r}', flush=True)
        raise HTTPException(503, f'preview launch failed ({type(exc).__name__} at {where}); try again or report this')


def _v28_preview_launch(project_id: str, version_id: str, request: Request) -> dict:
    _require_durable_backend('Real running preview')
    try:
        external_preview_url('probe', os.getenv('PREVIEW_DOMAIN_TEMPLATE'))
    except PreviewBackendUnavailable as exc:
        raise HTTPException(503, f'preview routing not configured: {exc}') from exc
    key = _preview_key(project_id, request)

    try:
        version = _v28.engine.workspace.get(project_id=key, version_id=version_id)
    except KeyError:
        raise HTTPException(404, 'version not found')
    try:
        repository = version.repository()
        parse_preview_contract(repository)
        parse_web_saas_acceptance_plan(repository)
    except NotPreviewable as exc:
        # Deterministic property of an immutable version: answer now instead
        # of creating a row and spending a worker slot to learn the same thing.
        return JSONResponse(status_code=422, content={'status': 'NOT_PREVIEWABLE', 'reason': str(exc)})

    preview_repo = PostgresPreviewRepository(_v28_pool)
    # review S3 (2026-11-26): the same version's preview, still starting or running, is reused -- a day-long preview is
    # not a new container on every launch (one host carries them all)
    live = preview_repo.live_for(key, version_id)
    if live is not None:
        return JSONResponse(status_code=202, content={"status": "REUSED", "preview_id": live})
    preview_id = f"prv_{uuid.uuid4().hex}"
    preview_repo.create(preview_id, key, version_id, ttl_seconds=_PREVIEW_TTL_SECONDS)

    redis_url = os.getenv('OMNI_REDIS_URL', 'redis://127.0.0.1:6379/0')
    try:
        enqueue_build(redis_url, "omni_prod.worker_tasks.execute_preview_launch",
                      preview_id, key, version_id, job_id=preview_id, queue_name=PREVIEW_QUEUE)
    except Exception as exc:
        preview_repo.mark_failed(preview_id, error=f'could not dispatch preview launch: {exc}'[:2000])
        raise HTTPException(503, 'preview launch could not be dispatched; try again') from exc

    return JSONResponse(status_code=202, content={"status": "STARTING", "preview_id": preview_id})

@app.get('/api/v28/projects/{project_id}/previews/{preview_id}')
def v28_preview_status(project_id: str, preview_id: str, request: Request) -> dict:
    _require_durable_backend('Real running preview')
    key = _preview_key(project_id, request)
    preview_repo = PostgresPreviewRepository(_v28_pool)
    try:
        preview = preview_repo.get(preview_id, key)
    except KeyError:
        raise HTTPException(404, "Preview not found or access denied")
    acceptance = preview_repo.get_acceptance(key, preview['version_id'], preview_id)
    return _preview_public_view(preview, project_id, acceptance)

class V28PreviewSharing(BaseModel):
    mode: str = Field(pattern='^(PRIVATE|SHARED|PUBLIC)$')


def _owned_preview(project_id: str, preview_id: str, request: Request) -> dict:
    _require_durable_backend('Real running preview')
    key = _preview_key(project_id, request)
    try:
        return PostgresPreviewRepository(_v28_pool).get(preview_id, key)
    except KeyError:
        raise HTTPException(404, "Preview not found or access denied")


def _access_url(preview_url: str, token: str) -> str:
    from .preview_access import QUERY_PARAM
    return preview_url.rstrip('/') + '/?' + QUERY_PARAM + '=' + token


@app.post('/api/v28/projects/{project_id}/previews/{preview_id}/access')
def v28_preview_access(project_id: str, preview_id: str, request: Request) -> dict:
    """Autonomous completion §4: the owner's short-lived link into a private
    preview (the router exchanges it for an HttpOnly cookie)."""
    from .preview_access import PreviewAccess
    preview = _owned_preview(project_id, preview_id, request)
    if preview['status'] != 'RUNNING' or not preview.get('preview_url'):
        raise HTTPException(409, detail={'error': 'preview_not_running'})
    account = _v28.account(_v28_bearer(request))
    token, expires = PreviewAccess(_v28_pool).issue(preview_id, kind='owner', issued_to=str(account.id))
    return {'preview_id': preview_id, 'url': _access_url(preview['preview_url'], token), 'expires_at': expires,
            'access_mode': preview.get('access_mode') or 'PRIVATE'}


@app.post('/api/v28/projects/{project_id}/previews/{preview_id}/sharing')
def v28_preview_sharing(project_id: str, preview_id: str, req: V28PreviewSharing, request: Request) -> dict:
    """PRIVATE (revokes share links), SHARED (returns a 7-day share link) or PUBLIC."""
    from .preview_access import PreviewAccess
    preview = _owned_preview(project_id, preview_id, request)
    access = PreviewAccess(_v28_pool)
    access.set_mode(preview_id, req.mode)
    out = {'preview_id': preview_id, 'access_mode': req.mode}
    if req.mode == 'SHARED' and preview.get('preview_url'):
        account = _v28.account(_v28_bearer(request))
        token, expires = access.issue(preview_id, kind='share', issued_to=str(account.id))
        out.update(share_url=_access_url(preview['preview_url'], token), expires_at=expires)
    return out


@app.delete('/api/v28/projects/{project_id}/previews/{preview_id}')
def v28_preview_stop(project_id: str, preview_id: str, request: Request):
    _require_durable_backend('Real running preview')
    key = _preview_key(project_id, request)
    try:
        outcome = PostgresPreviewRepository(_v28_pool).request_stop(preview_id, key)
    except KeyError:
        raise HTTPException(404, "Preview not found or access denied")

    cleanup = 'not_needed'
    if outcome['needs_cleanup']:
        host = outcome.get('runtime_host')
        redis_url = os.getenv('OMNI_REDIS_URL', 'redis://127.0.0.1:6379/0')
        try:
            # Container + workdir live on the launching worker's host; with
            # no host recorded yet the launch task itself tears down (it sees
            # STOPPED on its next conditional write).
            enqueue_build(redis_url, "omni_prod.worker_tasks.stop_preview_task", preview_id,
                          job_id=f'stop-{preview_id}-{uuid.uuid4().hex[:8]}',
                          **({'queue_name': preview_host_queue(host)} if host else {}))
            cleanup = 'enqueued'
        except Exception as exc:
            # STOPPED is durable; cleanup is retried by repeating DELETE.
            raise HTTPException(503, 'preview marked STOPPED but cleanup could not be dispatched; retry DELETE') from exc

    return JSONResponse(status_code=202 if cleanup == 'enqueued' else 200,
                        content={'preview_id': preview_id, 'status': outcome['status'],
                                 'changed': outcome['changed'], 'cleanup': cleanup})

#
# M4: natural-language product modification.
#
# Same async shape as M1/M3 above: the API never runs the candidate build
# itself. It validates the target version has an M4B-durable spec (M4B:
# "never load latest spec when modifying an older version" -- checked here,
# not guessed), reserves credits (M4G) and durably records the request
# (create() + create_outbox() in the same transaction as the reservation,
# the same transactional-outbox shape job_repository.py established for
# builds) before enqueueing. worker_tasks.execute_modification_job does the
# real work; PostgresModificationRepository.accept()/reject()/rollback()
# (M4D) are the only ways a candidate becomes -- or is kept from becoming --
# the project's current version.
#
# DEVIATION: target_markets/rights_evidence are captured durably at creation
# time (modification_requests.target_markets_json/rights_evidence_json,
# migration 016) rather than re-read from _v28's in-memory per-project state
# when the worker runs, since the worker is commonly a separate process/host
# and must not depend on the API process's own memory for a
# compliance-relevant gate input -- see modification_repository.create()'s
# docstring.

_MODIFICATION_CREDITS = int(os.getenv('OMNI_MODIFICATION_CREDITS', '30'))

def _modification_error_words(d, request: Request):
    """The message a customer reads for a failed change. A refused screenshot fix is stored as a code (`shot_fix:<code>`, N3 of the
    review of 51591f5) and worded here in the customer's language; every other change keeps the text it always had."""
    code = str(d.error_code or '')
    if code.startswith('shot_fix:'):
        from . import shot_fix as SF
        return SF.sentence(code.split(':', 1)[1], _lang(request))
    if code.startswith('customer_files:'):
        from .customer_files import change as CF
        return CF.sentence(code.split(':', 1)[1], _lang(request))
    if code.startswith('own_picture:'):
        from . import own_pictures_change as OC
        return OC.sentence(code.split(':', 1)[1], _lang(request))
    return d.error_message


def _hold_project(cur, account_id: str, project_id: str) -> None:
    try:
        hold_live_project(cur, owner_id=account_id, project_id=project_id)
    except ProjectLifecycleError as exc:
        raise HTTPException(410, detail={'error': 'project_gone', 'message': str(exc)}) from exc

def _modification_key(project_id: str, request: Request) -> str:
    token = _v28_bearer(request)
    try:
        _, key = _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    return key

def _own_pictures_followup(project_id: str, account_id: str, key: str, version_id: str, req, request: Request,
                           files: list | None = None, box: dict | None = None):
    """(the followup with the server's mark, what was planned) for pictures that go to named places of this version, or
    None for every other change. An uncertain place is asked (409), never guessed."""
    from . import own_pictures as OP
    if not req.attachment_ids or not OP.enabled(account_id):
        return None
    from . import own_pictures_change as OC
    from .attachments import AttachmentError, public
    try:
        attachments = [public(a) for a in _attachments().many(project_id=project_id, account_id=account_id,
                                                              ids=req.attachment_ids)]
    except AttachmentError as exc:
        raise HTTPException(exc.status, detail={'error': exc.code, 'message': str(exc)}) from exc
    supervisor, spent = _supervisor(key, account_id), {}
    row = supervisor.briefs.latest(project_id)
    if not OP.website(row.brief if row is not None else None):
        return None                                     # websites only: a game keeps the change road as it was
    choose = OP.chooser(supervisor._interpreter(project_id, account_id, None), account_id=account_id,
                        project_id=project_id, spent=spent)
    from .customer_files import change as CF
    repository = CF.without_files(_version_repository(key, version_id))
    from .game_free.edit import is_free_game
    if is_free_game(repository):
        return None
    lang = _lang(request)
    try:
        planned = OC.plan(repository, req.followup, attachments, choose=choose, picked=req.picture_place, files=files,
                          box=box)
    except ValueError as exc:
        raise HTTPException(422, detail={'error': 'picture_place_invalid', 'message': str(exc)}) from exc
    if planned['status'] == 'pass':
        return None
    if planned['status'] == 'ask':
        raise HTTPException(409, detail={'error': 'picture_place_question', 'choices': planned['choices'][:OP.SHOWN],
                                         'message': OP.question(lang, planned['count'], planned['choices'], planned['numbers'])})
    if planned['status'] == 'ask_add':
        raise HTTPException(409, detail={'error': 'picture_place_question', 'choices': [],
                                         'message': OC.sentence('several_pictures', lang)})
    return OC.followup_of(req.followup, project_id, planned), {
        'target': None, 'anchor': None, 'attachments': [a['id'] for a in attachments], 'plain': planned['plain'],
        'places': [i['place'] for i in planned['items']]}


def _refuses_own_mark(followup: str) -> bool:
    from .own_pictures_change import carries_mark
    return carries_mark(followup)


def _apply_credits(req) -> int:
    """The credits a modification is admitted with. A screenshot-fix apply is free to the customer while OMNI_SHOT_FIX_BILLING is
    measure_only (the owner, 2026-11-29): 0. Any other modification keeps its price, and never reads the billing flag."""
    if getattr(req, '_files_free', False):
        return 0                                    # the customer's own files, put in place by code with no model
    if getattr(req, '_own_free', False):
        return 0                                    # the customer's own pictures, put in place with no model (own_pictures)
    if not req.shot_fix:
        return _MODIFICATION_CREDITS
    from . import shot_fix as SF
    return SF.apply_credits(_MODIFICATION_CREDITS, SF.billing())


_SHOT_FIX_PENDING = ('QUEUED', 'RUNNING', 'READY_FOR_REVIEW')


def _refuse_pending_shot_fix(cur, key: str, followup: str, request) -> None:
    """The apply of a screenshot fix is free in measure mode, so it is bounded another way: at most ONE apply per fix (its
    fingerprint) per project that is queued, running or waiting for the customer's review. A second click while one is pending is
    refused in the customer's words, before anything is reserved. Serialized per fix with a transaction advisory lock, so two
    clicks at once cannot both pass the check."""
    from . import shot_fix as SF
    project_id, fingerprint = SF.ref_of(followup)
    cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (f'shot-fix-apply:{key}:{fingerprint}',))
    cur.execute('SELECT 1 FROM modification_requests WHERE project_id = %s AND starts_with(followup, %s) AND status = ANY(%s) LIMIT 1',
                (key, f'{SF.REF_MARK}{project_id}:{fingerprint}', list(_SHOT_FIX_PENDING)))
    if cur.fetchone() is not None:
        raise HTTPException(409, detail={'error': 'shot_fix_pending', 'message': SF.sentence('fix_pending', _lang(request))})


def _files_answer(code: str, lang: str) -> HTTPException:
    from .customer_files import change as CF
    detail = {'error': f'customer_files_{code}', 'message': CF.sentence(code, lang)}
    if code == 'which':                                   # the one question, with the two answers code can act on
        detail.update(error='customer_files_question', apply=CF.button('apply', lang), keep=CF.button('keep', lang))
    return HTTPException(409, detail=detail)


def _customer_files_button(project_id: str, key: str, version_id: str, req, request: Request) -> str:
    """The card's button: the files as chosen, by code. -> the followup with the server's mark."""
    from .customer_files import change as CF
    store = _customer_files(project_id, request)          # flag off, another account or a game: refused there
    try:
        metas = store.list()
    except Exception:
        raise HTTPException(503, detail={'error': 'files_unavailable',
                                         'message': CF.sentence('unreadable', _lang(request))}) from None
    if not CF.outdated(metas, _version_repository(key, version_id)):
        raise _files_answer('nothing_to_change', _lang(request))
    return CF.followup_of(req.followup, project_id, True)


def _customer_files_context(project_id: str, account_id: str, key: str, version_id: str, req, request: Request):
    """What a typed change has to know about the customer's files: (store, rows, the version, the list the reading gets),
    or None when the change has nothing to do with files."""
    if req.shot_fix or req.target or req.keep_files or not _customer_files_on(account_id):
        return None
    from .customer_files import change as CF
    try:
        store = _customer_files(project_id, request)
    except HTTPException:
        return None                                       # a game, or no storage: the change as before
    repository = _version_repository(key, version_id)
    try:
        metas = store.list()
    except Exception:
        logging.getLogger(__name__).exception('CUSTOMER_FILES the list could not be read for a change')
        raise _files_answer('which', _lang(request)) from None       # not known: asked, never guessed
    listed = CF.entries(metas, repository)
    return (store, metas, repository, listed) if listed else None


def _customer_files_reading(project_id: str, account_id: str, key: str, req, listed: list) -> dict:
    """The same one call that reads own pictures, here for a message with no picture to place."""
    from . import own_pictures as OP
    supervisor = _supervisor(key, account_id)
    choose = OP.chooser(supervisor._interpreter(project_id, account_id, None), account_id=account_id,
                        project_id=project_id, spent={})
    return OP.read(req.followup, 0, [], choose, files=listed)


@app.post('/api/v28/projects/{project_id}/versions/{version_id}/modifications')
def v28_propose_modification(project_id: str, version_id: str, req: V28ModificationRequest, request: Request) -> dict:
    _require_durable_backend('Natural-language product modification')
    token = _v28_bearer(request)
    try:
        account, key = _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc

    try:
        _v28.engine.workspace.get(project_id=key, version_id=version_id)
    except KeyError:
        raise HTTPException(404, 'version not found')
    try:
        PostgresSpecRepository(_v28_pool).get(version_id, key)
    except SpecNotFound:
        raise HTTPException(422, 'this version predates spec tracking (M4B) and cannot be modified through this pipeline')

    followup = req.followup
    visual = None
    # B1 (review of ebd09fd): the mark of a stored screenshot fix is the server's to write. A customer's own text that holds it
    # is refused, loudly and in words, whichever way it arrives (the followup, the picked element, an image's note).
    if _refuses_shot_mark(req.followup, req.target):
        raise _shot_mark_refused(request)
    if _refuses_own_mark(f'{req.followup} {req.target or ""}'):
        raise HTTPException(422, detail={'error': 'own_picture_mark', 'message': 'the request holds a mark only the server writes'})
    if req.customer_files and (req.shot_fix or req.target or req.attachment_ids or req.picture_place):
        raise HTTPException(422, detail={'error': 'customer_files_alone', 'message': 'the files update takes nothing else with it'})
    from .customer_files import change as CF
    if CF.carries_mark(f'{req.followup} {req.target or ""}'):
        raise HTTPException(422, detail={'error': 'customer_files_mark', 'message': 'the request holds a mark only the server writes'})
    button = _customer_files_button(project_id, key, version_id, req, request) if req.customer_files else None
    context = None if req.customer_files else _customer_files_context(project_id, account.id, key, version_id, req, request)
    box: dict = {}
    own = None if button or req.shot_fix or req.target else _own_pictures_followup(
        project_id, account.id, key, version_id, req, request, context[3] if context else None, box)
    decided, plain = ('pass', None), False
    if context:
        store, metas, repository, listed = context
        reading = box.get('reading') or _customer_files_reading(project_id, account.id, key, req, listed)
        plain = CF.is_whole(reading) and (own is None or own[1]['plain'])
        decided = CF.decide(reading, listed, metas, repository, plain)
        if decided == ('say', 'nothing_to_change') and own:
            decided = ('pass', None)                          # the files are as asked; the pictures are still to do
        if decided[0] == 'say':
            raise _files_answer(decided[1], _lang(request))
    takes = decided[0] == 'files'
    req._files_free = bool(button) or takes and plain and own is None
    req._own_free = bool(own and own[1]['plain']) and (not takes or plain)
    if button:
        followup = button
    elif own:
        followup, visual = own
    if req.shot_fix:
        followup = _shot_fix_followup(project_id, account.id, version_id, req.shot_fix, _lang(request))
    elif not own and (req.target or req.attachment_ids):
        followup, visual = _visual_followup(project_id, account.id, key, version_id, req)
        if _refuses_shot_mark(followup):
            raise _shot_mark_refused(request)
        if _refuses_own_mark(followup):                 # an image's note is the customer's text too
            raise HTTPException(422, detail={'error': 'own_picture_mark', 'message': 'the request holds a mark only the server writes'})
        if CF.carries_mark(followup):
            raise HTTPException(422, detail={'error': 'customer_files_mark', 'message': 'the request holds a mark only the server writes'})
    if takes:
        followup = CF.followup_of(followup, project_id, plain and own is None and not req.attachment_ids, decided[1])

    modification_id = f"mod_{uuid.uuid4().hex}"
    mods = PostgresModificationRepository(_v28_pool)
    rights_evidence = [e.to_dict() for e in _v28._rights_evidence.get(key, [])]

    from .modification_admission import admit_modification
    from .qa_budget import QABudgetDenied
    qa_policy, internal_qa = _internal_qa_funding(account.id)
    with _v28_pool.connection() as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                _hold_project(cur, account.id, project_id)   # no new change for a project deleted meanwhile
                if req.shot_fix:
                    _refuse_pending_shot_fix(cur, key, followup, request)
                if req._files_free:                    # free, so bounded: one files update waiting per project
                    from .customer_files import change as CF
                    cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (f'customer-files:{key}',))
                    cur.execute('SELECT 1 FROM modification_requests WHERE project_id = %s AND strpos(followup, %s) > 0 '
                                'AND status = ANY(%s) LIMIT 1', (key, CF.MARK, list(_SHOT_FIX_PENDING)))
                    if cur.fetchone() is not None:
                        raise HTTPException(409, detail={'error': 'customer_files_pending',
                                                         'message': CF.sentence('pending', _lang(request))})
                if req._own_free:                    # free, so bounded: one picture change waiting per project
                    cur.execute('SELECT pg_advisory_xact_lock(hashtext(%s))', (f'own-picture:{key}',))
                    cur.execute('SELECT 1 FROM modification_requests WHERE project_id = %s AND strpos(followup, %s) > 0 '
                                'AND status = ANY(%s) LIMIT 1', (key, '148ai-own-picture:', list(_SHOT_FIX_PENDING)))
                    if cur.fetchone() is not None:
                        raise HTTPException(409, detail={'error': 'own_picture_pending',
                                                         'message': {'he': 'יש כבר שינוי תמונה שמחכה. אשרו או דחו אותו קודם.',
                                                                     'ar': 'هناك تغيير صورة بانتظاركم. وافقوا عليه أو ارفضوه أولًا.'}
                                                         .get(_lang(request), 'A picture change is already waiting. Accept or reject it first.')})
                try:
                    admission = admit_modification(
                        cur, subscriptions=_v28.subscriptions, modification_id=modification_id,
                        account_id=account.id, project_id=key, cost_class=CostClass.STANDARD.value,
                        credits=_apply_credits(req), internal_qa=internal_qa, qa_policy=qa_policy)
                except QABudgetDenied as exc:
                    logging.getLogger(__name__).warning('internal QA modification refused: %s', exc)
                    raise HTTPException(402, detail={'error': 'qa_budget_denied'}) from exc
                if not admission.allowed:
                    raise HTTPException(402, admission.reason)
                mods.create(
                    cur, modification_id=modification_id, project_id=key, user_id=account.id,
                    source_version_id=version_id, followup=followup,
                    target_markets=tuple(req.target_markets), rights_evidence=rights_evidence,
                )
                mods.create_outbox(cur, modification_id=modification_id)

    if takes and decided[1]:                  # the words took these off: the card says so too (the mark holds them for the worker)
        _files_call(lambda: context[0].withdraw(decided[1]))
    redis_url = os.getenv('OMNI_REDIS_URL', 'redis://127.0.0.1:6379/0')
    try:
        enqueue_build(redis_url, "omni_prod.worker_tasks.execute_modification_job", modification_id, job_id=modification_id)
        mods.mark_outbox_enqueued(modification_id)
        dispatch = "enqueued"
    except Exception:
        # Durably accepted already (request + reservation + outbox row are
        # committed); the outbox relay re-dispatches rows with
        # enqueued_at IS NULL, same as the build path above.
        dispatch = "deferred"

    return JSONResponse(status_code=202, content={"status": "queued", "modification_id": modification_id, "dispatch": dispatch,
                                                  **({'visual_edit': visual} if visual else {})})

@app.get('/api/v28/projects/{project_id}/modifications/latest')
def v28_modification_latest(project_id: str, request: Request) -> dict:
    """The project's most recent modification (or none), same shape as the
    status route, so a reloaded workspace can resume polling or review."""
    _require_durable_backend('Natural-language product modification')
    key = _modification_key(project_id, request)
    d = PostgresModificationRepository(_v28_pool).latest_for_project(key)
    if d is None:
        return {'modification_id': None, 'status': None}
    return {
        'modification_id': d.id, 'status': d.status, 'classification': d.classification,
        'classification_reason': d.classification_reason, 'source_version_id': d.source_version_id,
        'promoted_version_id': d.promoted_version_id, 'repair_rounds': d.repair_rounds,
        'error_code': d.error_code, 'error_message': _modification_error_words(d, request),
        'created_at': d.created_at, 'completed_at': d.completed_at,
    }

@app.post('/api/v28/projects/{project_id}/modifications/{modification_id}/cancel')
def v28_modification_cancel(project_id: str, modification_id: str, request: Request) -> dict:
    """Autonomous completion §5: stop a change like a build."""
    from .build_control import ModificationJobs
    key = _modification_key(project_id, request)
    account = _v28.account(_v28_bearer(request))
    try:
        outcome = ModificationJobs(_v28_pool).request_cancel(modification_id, key, requested_by=str(account.id))
    except KeyError:
        raise HTTPException(404, "Modification not found or access denied")
    if outcome == 'cancelled':
        _v28.subscriptions.release(build_id=modification_id)
    return {'modification_id': modification_id, 'outcome': outcome}


@app.get('/api/v28/projects/{project_id}/modifications/{modification_id}/events')
def v28_modification_events(project_id: str, modification_id: str, request: Request, after: int = 0) -> dict:
    from .build_control import ModificationJobs
    key = _modification_key(project_id, request)
    try:
        events = ModificationJobs(_v28_pool).events(modification_id, key, after=max(0, int(after)))
    except KeyError:
        raise HTTPException(404, "Modification not found or access denied")
    return {'modification_id': modification_id, 'events': events}


@app.get('/api/v28/projects/{project_id}/modifications/{modification_id}')
def v28_modification_status(project_id: str, modification_id: str, request: Request) -> dict:
    _require_durable_backend('Natural-language product modification')
    key = _modification_key(project_id, request)
    try:
        d = PostgresModificationRepository(_v28_pool).get_details(modification_id, key)
    except KeyError:
        raise HTTPException(404, 'modification not found or access denied')
    if d.status == 'QUEUED':
        idle_gate.note_waiting(os.getenv('OMNI_REDIS_URL', '').strip())
    return {
        'modification_id': modification_id, 'status': d.status,
        'classification': d.classification, 'classification_reason': d.classification_reason,
        'billable': d.billable, 'source_version_id': d.source_version_id,
        'promoted_version_id': d.promoted_version_id, 'repair_rounds': d.repair_rounds,
        'evidence': strip_internal_economics(d.evidence), 'error_code': d.error_code,
        'error_message': _modification_error_words(d, request),
        'created_at': d.created_at, 'started_at': d.started_at, 'completed_at': d.completed_at,
        'accepted_at': d.accepted_at, 'rejected_at': d.rejected_at,
    }

@app.get('/api/v28/projects/{project_id}/modifications/{modification_id}/candidate')
def v28_modification_candidate(project_id: str, modification_id: str, request: Request) -> dict:
    """The reviewable candidate for a READY_FOR_REVIEW modification: a
    summary (not full file content, matching _repo_summary's use elsewhere)
    of the pending repository plus the full candidate spec, so the person
    can decide accept/reject before anything touches project_versions."""
    _require_durable_backend('Natural-language product modification')
    key = _modification_key(project_id, request)
    try:
        candidate = PostgresModificationRepository(_v28_pool).get_candidate(modification_id, key)
    except KeyError:
        raise HTTPException(404, 'no reviewable candidate for this modification '
                                 '(wrong status, not found, or access denied)')
    return {'modification_id': modification_id, 'repository': _repo_summary(candidate['repository']),
            'spec': candidate['spec'].to_dict()}

@app.post('/api/v28/projects/{project_id}/modifications/{modification_id}/accept')
def v28_modification_accept(project_id: str, modification_id: str, req: V28ModificationAcceptRequest, request: Request):
    _require_durable_backend('Natural-language product modification')
    key = _modification_key(project_id, request)
    try:
        outcome = PostgresModificationRepository(_v28_pool).accept(
            modification_id, key, workspace=_v28.engine.workspace,
            spec_repo=PostgresSpecRepository(_v28_pool), message=req.message, force=req.force,
        )
    except KeyError:
        raise HTTPException(404, 'modification not found or access denied')
    if outcome['accepted']:
        return outcome
    # M4D.1: 'conflict_detected_at_commit' no longer exists -- accept() now
    # detects a stale source atomically, inside workspace.commit()'s own
    # lock, strictly before any ProjectVersion is written, so there is only
    # one conflict outcome now, never a post-commit one.
    status_code = 409 if outcome['reason'] == 'conflict' else 422
    return JSONResponse(status_code=status_code, content=outcome)

@app.post('/api/v28/projects/{project_id}/modifications/{modification_id}/reject')
def v28_modification_reject(project_id: str, modification_id: str, req: V28ModificationRejectRequest, request: Request):
    _require_durable_backend('Natural-language product modification')
    key = _modification_key(project_id, request)
    try:
        outcome = PostgresModificationRepository(_v28_pool).reject(modification_id, key, reason=req.reason)
    except KeyError:
        raise HTTPException(404, 'modification not found or access denied')
    if not outcome['rejected']:
        return JSONResponse(status_code=422, content=outcome)
    return outcome

# ---------------------------------------------------------------------------
# Attachments + Visual Edit (founder directive 2026-10-11: Conversation UX +
# Visual Editing). Reuses the workspace's artifact bucket, the modification
# pipeline and its versions/verification/preview; no new build engine.

def _attachments():
    from .attachments import AttachmentRepository
    store = getattr(_v28.engine.workspace, 'storage', None)
    if _v28_pool is None or store is None:
        raise HTTPException(503, detail={'error': 'attachments_unavailable',
                                         'message': 'image attachments need PostgreSQL and durable object storage'})
    repo = AttachmentRepository(_v28_pool, store)
    if not repo.schema_ready():
        raise HTTPException(503, detail={'error':'attachments_not_ready','missing_migration':'038_conversation_attachments',
                                         'message':'Image attachments require database migration 038 on this deployment.'})
    return repo


def _owner(project_id: str, request: Request):
    token = _v28_bearer(request)
    try:
        return _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc


@app.post('/api/v28/projects/{project_id}/attachments')
def v28_attachment_upload(project_id: str, req: V28AttachmentUpload, request: Request) -> dict:
    from .attachments import AttachmentError, decode_base64, public
    from . import image_reading as IR
    account, key = _owner(project_id, request)
    repo = _attachments()
    reading_allowed = IR.allowed(account.id)        # first: an unknown OMNI_IMAGE_READING raises before anything is stored
    try:
        data = decode_base64(req.data_base64)
        row = repo.create(project_id=project_id, account_id=account.id, kind=req.kind, data=data, annotation=req.annotation)
    except AttachmentError as exc:
        raise HTTPException(exc.status, detail={'error': exc.code, 'message': str(exc)}) from exc
    if reading_allowed and row['kind'] == 'image':  # a screenshot of a build is the shot-fix's, not a picture to understand
        # the picture is stored either way; the reading is its own outcome, with a code when it failed (never a silent skip)
        record = IR.read_attachment(repo, row, data, account_id=account.id, project_id=project_id,
                                    supervisor=_supervisor(key, account.id))
        if record is not None:
            row = repo.get(project_id=project_id, account_id=account.id, attachment_id=row['id'])
    return public(row)


@app.post('/api/v28/voice')
async def v28_voice(request: Request, project_id: str = '', lang: str = 'he') -> dict:
    """The words of one recording (the body is the audio), for the person to edit in the box. Nothing is sent to the conversation. The
    account is the session's; a project must be its own, and none is needed before the first message creates one."""
    import time
    from starlette.concurrency import run_in_threadpool
    from .intake import voice
    began = time.monotonic()                                # the function's limit counts the upload too

    def who():
        if project_id:
            return _owner(project_id, request)[0]
        try:
            return _v28.account(_v28_bearer(request))
        except PermissionError as exc:
            raise HTTPException(401, str(exc)) from exc
    account = await run_in_threadpool(who)
    if not voice.allowed(account.id):                       # an unknown OMNI_VOICE_TRANSCRIBE raises here
        raise HTTPException(403, detail={'error': 'voice_not_enabled'})
    data = bytearray()
    try:
        async for piece in request.stream():
            data += piece
            if len(data) > voice.MAX_BYTES:
                raise voice.VoiceFailed('too_large')
        reservations, enqueue = _sketch_reservations()      # the one reserved route of the intake worker, or (None, None)
        if reservations is None:
            raise voice.VoiceFailed('not_connected', 'no reservation service or queue on this host')
        from .queueing import redis_connection
        store = voice.Store(redis_connection(os.environ['OMNI_REDIS_URL'].strip()))
        text = await run_in_threadpool(voice.transcribe, reservations, store, enqueue, account_id=account.id,
                                       project_id=project_id or voice.NO_PROJECT, data=bytes(data), lang=lang,
                                       wait=voice.WAIT_SECONDS - (time.monotonic() - began))
    except voice.VoiceFailed as exc:
        logging.getLogger(__name__).warning('VOICE_FAILED %s', exc)        # a code and a reservation id, never audio or words
        raise HTTPException(exc.status, detail={'error': f'voice_{exc.code}'}) from exc
    return {'text': text}


def _hero_unavailable(exc: Exception, what: str, *, may_have_charged: bool = False):
    """An unexpected failure of the hero preview is a plain, controlled answer (502) and a log line with its type, never an unhandled 500 (production 2026-12-19).
    The sentence about money is true for the step: only the preview step asks the provider, and when its store write fails after Google answered the owner WAS
    charged once (a retry replays the kept request, so asking again does not pay again); the other steps charge nothing."""
    logging.getLogger(__name__).exception('game hero %s failed: %s', what, type(exc).__name__)
    money = ('it may have been charged once; asking again does not pay again' if may_have_charged
             else 'nothing was approved or charged by this step')
    return HTTPException(502, detail={'error': 'hero_preview_unavailable', 'message': f'the hero {what} could not be completed ({type(exc).__name__}); {money}'})


@app.get('/api/v28/projects/{project_id}/game-hero-preview')
def v28_game_hero_status(project_id: str, request: Request, attachment_id: str | None = None) -> dict:
    """Does THIS account get the hero preview? (OMNI_GAME_FREE_ART=owner and the owner's account; off for everyone else, so the card is not drawn.)
    With an attachment: the question about that photo and the answer that holds today (photo_consent), so a page that is loaded again does not ask what was answered."""
    from . import game_studio_art as GA
    account, _ = _owner(project_id, request)
    if not GA.art_enabled(account.id):
        return {'enabled': False}
    if attachment_id is None:
        return {'enabled': True}
    from . import game_hero_preview as HP
    from . import photo_consent as PC
    account, store = _hero_parts(project_id, request)
    sha = _hero_photo(project_id, account, attachment_id)[2]
    try:
        choice, final = PC.choice_of(store, project_id=project_id, photo_sha=sha), HP.is_rejected(store, project_id=project_id, photo_sha=sha)
    except Exception as exc:  # noqa: BLE001 -- an answer that cannot be read is said, never taken for "not asked"
        raise _hero_unavailable(exc, 'answer read') from exc
    return {'enabled': True, 'question': PC.question(), 'choice': choice, 'final': final}


def _hero_parts(project_id: str, request: Request):
    from . import game_studio_art as GA
    account, _ = _owner(project_id, request)
    if not GA.art_enabled(account.id):
        raise HTTPException(404, 'not available')
    store = getattr(_v28.engine.workspace, 'storage', None)
    if _v28_pool is None or store is None:
        raise HTTPException(503, detail={'error': 'hero_preview_unavailable', 'message': 'the hero preview needs PostgreSQL and durable object storage'})
    return account, store


def _hero_photo(project_id: str, account, attachment_id: str) -> tuple:
    """(row, bytes, digest) of the caller's own picture in this project. A missing row or object is 404; any other failure is said plainly (nothing was asked of the provider yet)."""
    import hashlib as _hashlib
    from .media_store import _absent
    repo = _attachments()
    try:
        row = repo.get(project_id=project_id, account_id=account.id, attachment_id=attachment_id)
        data = repo.read(row)
    except Exception as exc:  # noqa: BLE001
        if _absent(exc):
            raise HTTPException(404, 'attachment not found') from exc
        raise _hero_unavailable(exc, 'picture read') from exc
    return row, data, _hashlib.sha256(data).hexdigest()


def _photo_consent_needed(attachment_id: str) -> HTTPException:
    from . import photo_consent as PC
    return HTTPException(409, detail={'error': 'photo_consent_needed', 'attachment_id': attachment_id, 'message': PC.NEEDED['en'], 'messages': PC.NEEDED})


def _stop_build_with_photo(key: str, account_id: str, photo_sha: str) -> str | None:
    """The answer about a photo now allows less than before: a build of this project that is queued or running with this photo is stopped (the worker read the answer when it started). None: there is
    none; 'cancelled' / 'cancel_requested': stopped at once / at its next step; 'not_stopped': it could not be stopped, and the screen says so (the answer itself is kept)."""
    try:
        jobs = PostgresBuildRepository(_v28_pool)
        active = jobs.latest_for_project(key)
        if not active or active.get('status') not in ('queued', 'running'):
            return None
        asked = jobs.get_request(active['build_id'])
        if photo_sha not in str(asked.get('prompt') or '') or not _draws_photos((asked.get('build_contract') or {}).get('output_family'), account_id):
            return None                                 # another photo, or not a game: a website draws no character and makes no clips
        outcome = jobs.request_cancel(active['build_id'], key, requested_by=str(account_id))
    except Exception:  # noqa: BLE001 -- the answer is already kept; what failed is said on the screen
        logging.getLogger(__name__).exception('PHOTO_CONSENT_BUILD_NOT_STOPPED')
        return 'not_stopped'
    if outcome == 'cancelled':
        try:
            _v28.subscriptions.release(build_id=active['build_id'])
        except Exception:  # noqa: BLE001 -- the build IS stopped; its reservation is still held, and the log says so
            logging.getLogger(__name__).exception('PHOTO_CONSENT_RESERVATION_NOT_RELEASED build=%s', active['build_id'])
    return outcome if outcome in ('cancelled', 'cancel_requested') else None


def _draws_photos(output_family, account_id: str) -> bool:
    """Is this a free-form game with generated pictures: the only product that draws a character from a photo?"""
    from . import game_studio_art as GA
    from .game_free.flag import free_enabled
    return output_family == 'game' and free_enabled(account_id) and GA.art_enabled(account_id)


def _require_photo_answer(prompt: str, *, project_id: str, account_id: str, build_contract) -> None:
    """`prompt` is the build contract's: the lines that bind the pictures are there, and not in the text the screen sends.
    A free-form game of the owner with a photo that would become the hero is not started before the question about that photo was answered (photo_consent). The worker checks again and, with no
    answer, uses nothing of the photo; this only keeps the owner from paying for a game without the character they meant to have."""
    from . import photo_consent as PC
    if not _draws_photos(getattr(build_contract, 'output_family', ''), account_id):
        return
    try:
        waiting = PC.waiting_photo(prompt, store=getattr(_v28.engine.workspace, 'storage', None), project_id=project_id)
    except Exception as exc:  # noqa: BLE001 -- an answer that cannot be read does not start a build
        raise _hero_unavailable(exc, 'answer read') from exc
    if waiting is not None:
        raise _photo_consent_needed(waiting)


_HERO_TRANSLATION_SAID = {'he': 'שלב תרגום התיאור לא הצליח. לא חויבתם. אפשר לנסות שוב, ואם זה חוזר נבדוק את זה.',
                          'en': 'The step that translates the description did not succeed. You were not charged. You can try again, and if it keeps happening we will look into it.',
                          'ar': 'لم تنجح خطوة ترجمة الوصف. لم يتم خصم أي مبلغ. يمكنكم المحاولة مرة أخرى، وإذا تكرر ذلك سنفحص الأمر.'}


def _hero_look(project_id: str, description: str) -> tuple:
    """(look, note) of the hero preview: read from the whole request of the conversation, like the build's pictures (worker_tasks), so the hero and the rest are one set.
    The card sends only the message the photo came with. A request that cannot be read is logged and said, and that message is read alone."""
    from . import game_look, game_look_choice
    try:
        row = _brief_repo().latest(project_id)
    except Exception as exc:  # noqa: BLE001 -- said below, never silent
        logging.getLogger(__name__).error('HERO_LOOK_BRIEF_UNREAD project=%s: %s', project_id, type(exc).__name__)
        asked = game_look.read(description)
        return asked.look, '; '.join(n for n in (asked.note, 'the look was read from this message only: the saved request could not be read') if n)
    chosen = game_look_choice.held(row.brief) if row is not None else None
    if chosen is not None:                             # the look shown in the summary: the hero and the build's pictures read the same one
        return game_look_choice.VALUES[chosen], None
    asked = game_look.asked(description + '\n' + (row.brief.prompt or '') if row is not None else description)       # the later changes are at the end of the request: they win
    return asked.look, asked.note


def _hero_last_line(project_id: str, description: str) -> str | None:
    """The line that closes the hero's prompt (game_look_choice.last_line). An unreadable request is said by _hero_look; with none there is no approved look."""
    from . import game_look_choice as GLC
    try:
        row = _brief_repo().latest(project_id)
    except Exception as exc:  # noqa: BLE001 -- the same read as _hero_look's, which puts it in the note the owner sees
        logging.getLogger(__name__).error('HERO_LAST_LINE_BRIEF_UNREAD project=%s: %s', project_id, type(exc).__name__)
        return None
    return GLC.last_line(GLC.held(row.brief), description + '\n' + (row.brief.prompt or '')) if row is not None else None


def _hero_translator(rule: str, max_tokens: int):
    """The hero preview's translation: on the worker when this host routes model calls there (OMNI_INTAKE_VIA_WORKER), since this host has no
    model catalog (hero_translation); else in this process."""
    redis_url = os.getenv('OMNI_REDIS_URL', '').strip()
    if os.getenv('OMNI_INTAKE_VIA_WORKER') == '1' and redis_url:      # the worker's own OMNI_INTAKE_MODEL switch is checked there
        from .hero_translation import worker_translator
        return worker_translator(redis_url, rule, max_tokens=max_tokens)
    from .image_prompt import gateway_translator
    return gateway_translator(_routed_gateway(), rule, max_tokens=max_tokens)


@app.post('/api/v28/projects/{project_id}/game-hero-preview')
def v28_game_hero_preview(project_id: str, req: V28HeroPreview, request: Request) -> dict:
    """The owner's cartoon hero from his own picture, alone (one image request), BEFORE the price and the approval. Kept per photo: asking again costs nothing."""
    import base64 as _b64
    from . import game_hero_preview as HP
    from . import game_studio_art as GA
    from .image_prompt import ImagePromptError
    from .photo_consent import ConsentNeeded
    from .providers.image_provider import PostgresSubmissionJournal, build_image_provider
    account, store = _hero_parts(project_id, request)
    row, data, sha = _hero_photo(project_id, account, req.attachment_id)
    provider = build_image_provider(os.environ, journal=PostgresSubmissionJournal(_v28_pool), artifact_store=store)
    if provider is None:
        raise HTTPException(503, detail={'error': 'no_image_provider', 'message': 'no image provider is configured; no hero preview is made'})
    look, look_note = _hero_look(project_id, req.description)
    from . import game_look_choice as GLC
    wins = _hero_last_line(project_id, req.description)
    try:
        out = HP.preview(GLC.closing(provider, wins), store=store, translate=_hero_translator(GLC.translator_rule(wins), max_tokens=GLC.GAME_TRANSLATION_TOKENS), account_id=account.id, project_id=project_id,
                         build_id=f'preview-{project_id}-{sha[:16]}', description=GA.art_description(req.description), photo=(data, row['mime']), role=req.role,
                         look=look, look_note=look_note)
    except ConsentNeeded as exc:
        raise _photo_consent_needed(req.attachment_id) from exc
    except (GA.ArtError, ImagePromptError) as exc:
        detail = {'error': 'hero_preview_failed', 'message': str(exc)[:400]}
        if getattr(exc, 'translation_failed', False):      # the model call failed (its cause is logged once, at the translation point): the owner gets a sentence
            detail['messages'] = _HERO_TRANSLATION_SAID
        raise HTTPException(422, detail=detail) from exc
    except Exception as exc:  # noqa: BLE001 -- an unexpected failure is said plainly (502), not left as an unhandled 500
        raise _hero_unavailable(exc, 'preview', may_have_charged=True) from exc
    return {**{k: out[k] for k in ('hero_sha256', 'photo_sha256', 'quote_usd', 'reused', 'note')}, 'image_base64': _b64.b64encode(out['hero_png']).decode('ascii')}


@app.post('/api/v28/projects/{project_id}/game-hero-preview/consent')
def v28_photo_consent(project_id: str, req: V28PhotoConsent, request: Request) -> dict:
    """The owner's answer to the question about a photo of a person (photo_consent), given on the screen before the photo is sent anywhere to be drawn."""
    from . import game_studio_art as GA
    from . import photo_consent as PC
    account, store = _hero_parts(project_id, request)
    _row, _data, sha = _hero_photo(project_id, account, req.attachment_id)
    try:
        before = PC.choice_of(store, project_id=project_id, photo_sha=sha) if req.choice != PC.VIDEO else None
        kept = PC.record(store, project_id=project_id, photo_sha=sha, account_id=account.id, choice=req.choice, confirmed=req.confirmed, version=req.version, lang=req.lang)
    except GA.ArtError as exc:
        said = getattr(exc, 'messages', None)
        raise HTTPException(409, detail={'error': 'photo_consent_refused', 'message': str(exc)[:400], **({'messages': said} if said else {})}) from exc
    except Exception as exc:  # noqa: BLE001
        raise _hero_unavailable(exc, 'answer') from exc
    return {**kept, 'build': _stop_build_with_photo(_owner(project_id, request)[1], account.id, sha) if PC.narrower(before, kept['choice']) else None}


@app.post('/api/v28/projects/{project_id}/game-hero-preview/approve')
def v28_game_hero_approve(project_id: str, req: V28HeroApprove, request: Request) -> dict:
    from . import game_hero_preview as HP
    from . import game_studio_art as GA
    _account, store = _hero_parts(project_id, request)
    try:
        return HP.approve(store, project_id=project_id, photo_sha=req.photo_sha256, hero_sha=req.hero_sha256)
    except GA.ArtError as exc:
        raise HTTPException(409, detail={'error': 'hero_approval_refused', 'message': str(exc)[:400]}) from exc
    except Exception as exc:  # noqa: BLE001
        raise _hero_unavailable(exc, 'approval') from exc


@app.post('/api/v28/projects/{project_id}/game-hero-preview/reject')
def v28_game_hero_reject(project_id: str, req: V28HeroReject, request: Request) -> dict:
    from . import game_hero_preview as HP
    from . import game_studio_art as GA
    account, store = _hero_parts(project_id, request)
    try:
        kept = HP.reject(store, project_id=project_id, photo_sha=req.photo_sha256)
    except GA.ArtError as exc:
        raise HTTPException(409, detail={'error': 'hero_rejection_refused', 'message': str(exc)[:400]}) from exc
    except Exception as exc:  # noqa: BLE001
        raise _hero_unavailable(exc, 'rejection') from exc
    return {**kept, 'build': _stop_build_with_photo(_owner(project_id, request)[1], account.id, req.photo_sha256)}


@app.get('/api/v28/projects/{project_id}/attachments')
def v28_attachment_list(project_id: str, request: Request) -> dict:
    from .attachments import public
    account, _ = _owner(project_id, request)
    return {'attachments': [public(r) for r in _attachments().list(project_id=project_id, account_id=account.id)]}


@app.get('/api/v28/projects/{project_id}/attachments/{attachment_id}')
def v28_attachment_get(project_id: str, attachment_id: str, request: Request):
    from .attachments import AttachmentError
    account, _ = _owner(project_id, request)
    repo = _attachments()
    try:
        row = repo.get(project_id=project_id, account_id=account.id, attachment_id=attachment_id)
        data = repo.read(row)
    except KeyError:
        raise HTTPException(404, 'attachment not found')
    except AttachmentError as exc:
        raise HTTPException(exc.status, detail={'error': exc.code}) from exc
    return Response(content=data, media_type=row['mime'], headers={
        'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "default-src 'none'; sandbox", 'Content-Disposition': 'inline',
        'Cross-Origin-Resource-Policy': 'same-origin'})


@app.delete('/api/v28/projects/{project_id}/attachments/{attachment_id}')
def v28_attachment_delete(project_id: str, attachment_id: str, request: Request) -> dict:
    from .attachments import AttachmentError
    account, _ = _owner(project_id, request)
    try:
        return _attachments().delete(project_id=project_id, account_id=account.id, attachment_id=attachment_id)
    except KeyError:
        raise HTTPException(404, 'attachment not found')
    except AttachmentError as exc:
        raise HTTPException(exc.status, detail={'error': exc.code, 'message': str(exc)}) from exc


# ---- the customer's PDF and video (omni_prod/customer_files, OMNI_CUSTOMER_FILES; docs/design/customer-files.md) -------------
# A larger file arrives in bounded parts. Every route resolves the project's owner first; the file store can build no key
# outside that account and project.

def _customer_files_on(account_id) -> bool:
    from .customer_files import allowed
    return allowed(account_id)


def _project_is_game(project_id: str) -> bool:
    from .discovery import is_game
    if _v28_pool is None:                         # development memory mode keeps no brief
        return False
    row = _brief_repo().latest(project_id)
    return row is not None and is_game(row.brief)


def _customer_files(project_id: str, request: Request):
    from .customer_files import FileStore
    account, _ = _owner(project_id, request)
    if not _customer_files_on(account.id):
        raise HTTPException(404, detail={'error': 'files_not_enabled'})
    if _project_is_game(project_id):              # the files are for websites; a game project is as it was without them
        raise HTTPException(404, detail={'error': 'files_for_websites'})
    store = getattr(_v28.engine.workspace, 'storage', None)
    if store is None or getattr(store, 'client', None) is None:
        raise HTTPException(503, detail={'error': 'files_unavailable', 'message': 'files need durable object storage'})
    return FileStore(store, account_id=account.id, project_id=project_id)


def _files_call(call):
    from .customer_files import FileError
    try:
        return call()
    except FileError as exc:
        raise HTTPException(exc.status, detail={'error': exc.code, 'message': str(exc)}) from exc


class V28FileStart(BaseModel):
    name: str = Field(default='', max_length=300)
    size: int = Field(ge=1)                         # over the limit: FileStore.start says too_large, not a 422


class V28FileUse(BaseModel):
    link: bool = False
    show: bool = False
    text: str = Field(default='', max_length=8000)
    place: str = Field(default='', max_length=80)


def _file_view(meta: dict) -> dict:
    from .customer_files import public
    return {**public(meta), 'text': meta.get('text') or ''}


@app.post('/api/v28/projects/{project_id}/files')
def v28_file_start(project_id: str, req: V28FileStart, request: Request) -> dict:
    files = _customer_files(project_id, request)
    from .customer_files import PART_BYTES
    return {**_file_view(_files_call(lambda: files.start(name=req.name, size=req.size))), 'part_bytes': PART_BYTES}


async def _bounded_body(request: Request, limit: int) -> bytes:
    data = bytearray()
    async for piece in request.stream():
        data += piece
        if len(data) > limit:
            raise HTTPException(413, detail={'error': 'part_too_large', 'message': 'a part is at most 3 MB'})
    return bytes(data)


@app.put('/api/v28/projects/{project_id}/files/{file_id}/parts/{number}')
def v28_file_part(project_id: str, file_id: str, number: int, request: Request) -> dict:
    from anyio.from_thread import run
    from .customer_files import PART_BYTES
    files = _customer_files(project_id, request)          # the owner, before a byte of the body
    data = run(_bounded_body, request, PART_BYTES)
    return _files_call(lambda: files.put_part(file_id, number, data))


@app.post('/api/v28/projects/{project_id}/files/{file_id}/complete')
def v28_file_complete(project_id: str, file_id: str, request: Request) -> dict:
    files = _customer_files(project_id, request)
    return _file_view(_files_call(lambda: files.complete(file_id)))


@app.put('/api/v28/projects/{project_id}/files/{file_id}/use')
def v28_file_use(project_id: str, file_id: str, req: V28FileUse, request: Request) -> dict:
    files = _customer_files(project_id, request)
    return _file_view(_files_call(lambda: files.approve(file_id, link=req.link, text=req.text, show=req.show,
                                                        place=req.place)))


@app.get('/api/v28/projects/{project_id}/files')
def v28_file_list(project_id: str, request: Request, version_id: str | None = Query(default=None, max_length=80)) -> dict:
    files = _customer_files(project_id, request)
    metas = _files_call(files.list)
    outdated = None
    if version_id:                                  # does this version of the site show the files as chosen now?
        from .customer_files import change as CF
        _, key = _owner(project_id, request)
        outdated = CF.outdated(metas, _version_repository(key, version_id))
    return {'files': [_file_view(m) for m in metas], 'site_outdated': outdated}


@app.delete('/api/v28/projects/{project_id}/files/{file_id}')
def v28_file_delete(project_id: str, file_id: str, request: Request) -> dict:
    files = _customer_files(project_id, request)
    return _files_call(lambda: files.delete(file_id))


# ---- the saved game characters of the signed-in account (saved_characters.py) ----------------------------------------------
# Listing and deleting are not behind the video flag: what was kept can always be removed. The flag decides only whether the
# screen is offered (/api/v28/me `saved_characters`). The account comes from the session; an id is looked for under it alone.

_CHARACTER_SAID = {
    'character_not_found': {'he': 'הדמות לא נמצאה.', 'en': 'Character not found.', 'ar': 'الشخصية غير موجودة.'},
    'characters_unavailable': {'he': 'אי אפשר לגשת כרגע לדמויות השמורות. נסו שוב.', 'en': 'The saved characters cannot be reached right now. Try again.',
                               'ar': 'لا يمكن الوصول إلى الشخصيات المحفوظة الآن. حاولوا مرة أخرى.'},
    'character_partly_deleted': {'he': 'הדמות לא נמחקה עד הסוף: חלק מהקבצים עדיין שמורים. לחצו שוב על מחיקה.',
                                 'en': 'The character was not fully deleted: some of its files are still stored. Press delete again.',
                                 'ar': 'لم تُحذف الشخصية بالكامل: بعض ملفاتها ما زالت محفوظة. اضغطوا على الحذف مرة أخرى.'},
}


def _character_error(status: int, code: str) -> HTTPException:
    return HTTPException(status, detail={'error': code, 'messages': _CHARACTER_SAID[code]})


def _saved_characters(request: Request):
    from .saved_characters import SavedCharacters
    try:
        account = _v28.account(_v28_bearer(request))
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    store = getattr(_v28.engine.workspace, 'storage', None)
    if store is None:
        raise _character_error(503, 'characters_unavailable')
    return SavedCharacters(store, account_id=account.id)


def _own_character(character_id: str, request: Request, act):
    """`act(library, character_id)` on a character of the signed-in account; every failure said under its own code."""
    from .saved_characters import CharacterNotFound, PartlyDeleted
    library = _saved_characters(request)
    try:
        return act(library, character_id)
    except CharacterNotFound:
        raise _character_error(404, 'character_not_found') from None
    except PartlyDeleted as exc:
        logging.getLogger(__name__).error('SAVED_CHARACTER_PARTLY_DELETED %s: %s', character_id, exc)
        raise _character_error(502, 'character_partly_deleted') from exc
    except Exception as exc:  # noqa: BLE001 -- a store that does not answer is said, never an empty or a done answer
        logging.getLogger(__name__).exception('SAVED_CHARACTERS_UNAVAILABLE %s', character_id)
        raise _character_error(503, 'characters_unavailable') from exc


@app.get('/api/v28/me/characters')
def v28_characters(request: Request) -> dict:
    library = _saved_characters(request)
    try:
        return {'characters': library.list()}
    except Exception as exc:  # noqa: BLE001 -- never an empty list for a store that could not be read
        logging.getLogger(__name__).exception('SAVED_CHARACTERS_UNAVAILABLE list')
        raise _character_error(503, 'characters_unavailable') from exc


@app.get('/api/v28/me/characters/{character_id}/picture')
def v28_character_picture(character_id: str, request: Request):
    data, mime = _own_character(character_id, request, lambda library, cid: library.picture(cid))
    return Response(content=data, media_type=mime, headers={
        'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "default-src 'none'; sandbox", 'Content-Disposition': 'inline',
        'Cross-Origin-Resource-Policy': 'same-origin'})


@app.delete('/api/v28/me/characters/{character_id}')
def v28_character_delete(character_id: str, request: Request) -> dict:
    return _own_character(character_id, request, lambda library, cid: library.delete(cid))


# ---- warehouse 128: a stored image is read into a DRAFT the customer approves before anything is built ----------------
# A voice recording is not accepted here: the attachment store (migration 038) holds images only, and no speech-to-text
# provider is connected. The reader is OMNI_MEDIA_READER (default off: the customer is told to type the details).

class V28ReadingRequest(BaseModel):
    purpose: str = Field(pattern=r'^(handwritten_note|competitor_screenshot)$')
    request_key: str | None = Field(default=None, max_length=80)


class V28ReadingDecision(BaseModel):
    request_key: str | None = Field(default=None, max_length=80)


@app.post('/api/v28/projects/{project_id}/attachments/{attachment_id}/reading')
def v28_attachment_reading(project_id: str, attachment_id: str, req: V28ReadingRequest, request: Request) -> dict:
    from .attachments import AttachmentError, public
    from .intake import media_reading as MR
    account, key = _owner(project_id, request)
    repo = _attachments()
    try:
        row = repo.get(project_id=project_id, account_id=account.id, attachment_id=attachment_id)
        data = repo.read(row)                       # integrity-checked against the stored digest
    except KeyError:
        raise HTTPException(404, 'attachment not found')
    except AttachmentError as exc:
        raise HTTPException(exc.status, detail={'error': exc.code}) from exc
    lang = _lang(request) if request.query_params.get('lang') else None
    store = _conversation_store()
    if req.request_key and store.find_reply(project_id, req.request_key):
        return _conversation_view(project_id, lang, founder=_founder(account.id))     # a retried click: no second reading
    # the API host builds no model gateway (paid calls run on the worker): 'off' here, and 'gateway' fails loudly
    reader = MR.reader_from_env(gateway=None)
    turn = _supervisor(key, account.id).read_attachment(project_id=project_id, account_id=account.id,
                                                        attachment=public(row), data=data, purpose=req.purpose,
                                                        reader=reader, lang=lang, request_key=req.request_key)
    return _conversation_view(project_id, turn.language, turn, founder=_founder(account.id))


def _reading_decision(project_id: str, draft_fingerprint: str, req, request: Request, approve: bool) -> dict:
    from .attachments import public
    if not re.fullmatch(r'[0-9a-f]{64}', draft_fingerprint):
        raise HTTPException(422, detail={'error': 'bad_draft', 'message': 'a draft is named by its sha256 fingerprint'})
    account, key = _owner(project_id, request)
    lang = _lang(request) if request.query_params.get('lang') else None
    store = _conversation_store()
    if req.request_key and store.find_reply(project_id, req.request_key):
        return _conversation_view(project_id, lang, founder=_founder(account.id))
    sup = _supervisor(key, account.id)
    try:
        if approve:
            repo = _attachments()
            turn = sup.approve_reading(project_id=project_id, account_id=account.id,
                                       draft_fingerprint=draft_fingerprint, lang=lang, request_key=req.request_key,
                                       evidence=lambda att_id: public(repo.get(project_id=project_id,
                                                                               account_id=account.id,
                                                                               attachment_id=att_id)))
        else:
            turn = sup.discard_reading(project_id=project_id, account_id=account.id,
                                       draft_fingerprint=draft_fingerprint, lang=lang, request_key=req.request_key)
    except KeyError:
        raise HTTPException(404, detail={'error': 'draft_not_found'})
    return _conversation_view(project_id, turn.language, turn, founder=_founder(account.id))


# ---- warehouse 124: the customer sees the build in the conversation, takes a screenshot of it, and the model fixes the exact
# component. The image round is stored whole (both images, the window width, five evidence lines) whatever its outcome; the fix
# is applied only after the customer's one click, through the existing modification pipeline and its gates.

class V28ShotRequest(BaseModel):
    data_base64: str = Field(min_length=8, max_length=4_300_000)          # = attachments.MAX_BYTES as base64
    viewport_width: int = Field(ge=240, le=3840)                          # = shot_fix.WIDTH_MIN..WIDTH_MAX
    note: str | None = Field(default=None, max_length=500)
    request_key: str | None = Field(default=None, max_length=80)
    # I2 (review of ebd09fd): the version the preview the customer is looking at shows. The screenshot is read against THAT
    # version's sources; a version that is not the project's latest is refused before anything is stored or paid for.
    version_id: str | None = Field(default=None, min_length=1, max_length=160)


@app.post('/api/v28/projects/{project_id}/builds/{build_id}/shots')
def v28_build_shot(project_id: str, build_id: str, req: V28ShotRequest, request: Request) -> dict:
    from . import shot_fix as SF
    from .attachments import AttachmentError, decode_base64
    account, key = _owner(project_id, request)
    repo = _attachments()
    store = _conversation_store()
    lang = _lang(request) if request.query_params.get('lang') else None
    if req.request_key and store.find_reply(project_id, req.request_key):
        return _conversation_view(project_id, lang, founder=_founder(account.id))              # a retried upload: no second round
    try:
        details = PostgresBuildRepository(_v28_pool).get_details(build_id, internal_project_id=key)   # isolation: this project's
    except KeyError:
        raise HTTPException(404, detail={'error': 'build_not_found', 'message': SF.sentence('build_not_found', _lang(request))})
    if not details.result_version_id:
        raise HTTPException(409, detail={'error': 'build_has_no_version', 'message': SF.sentence('no_version', lang or 'he')})
    version_id = req.version_id or details.result_version_id            # no id sent: the build's own, which must still be the latest
    try:
        _v28.engine.workspace.get(project_id=key, version_id=version_id)           # this project's own version, or 404
        head = _v28.engine.workspace.current(key)
    except KeyError:
        raise HTTPException(404, detail={'error': 'version_not_found', 'message': SF.sentence('version_not_found', lang or 'he')})
    if head is None or head.id != version_id:                                       # before a byte is stored and before any paid call
        raise HTTPException(409, detail={'error': 'version_not_current', 'message': SF.sentence('version_not_current', lang or 'he')})
    try:
        work = _version_repository(key, version_id)
        reader = SF.reader_for(_supervisor(key, account.id), account_id=account.id, project_id=project_id,
                               request_key=req.request_key)
    except HTTPException:
        work, reader = {}, SF.FailedReader('version_unavailable', 'the photographed version could not be opened')
    try:
        SF.round_of(project_id=project_id, account_id=account.id, build_id=build_id, version_id=version_id,
                    work=work, data=decode_base64(req.data_base64), width=req.viewport_width, note=req.note or '',
                    lang=lang or 'he', repo=repo, reader=reader, store=store, request_key=req.request_key)
    except (AttachmentError, SF.ShotError) as exc:
        raise HTTPException(exc.status, detail={'error': exc.code, 'message': SF.upload_words(exc.code, lang or 'he')}) from exc
    return _conversation_view(project_id, lang, founder=_founder(account.id))


@app.get('/api/v28/projects/{project_id}/builds/{build_id}/shots')
def v28_build_shots(project_id: str, build_id: str, request: Request) -> dict:
    from . import shot_fix as SF
    _, key = _owner(project_id, request)
    try:
        PostgresBuildRepository(_v28_pool).get_details(build_id, internal_project_id=key)
    except KeyError:
        raise HTTPException(404, detail={'error': 'build_not_found', 'message': SF.sentence('build_not_found', _lang(request))})
    return {'build_id': build_id, 'screenshots': _build_screenshots(project_id, build_id)}


def _build_screenshots(project_id: str, build_id: str) -> list[dict]:
    """The screenshots of a build, from the conversation's own records: [] when there is no conversation store (never an error:
    a build's status does not depend on it)."""
    from . import shot_fix as SF
    try:
        return [SF.customer_record(r) for r in SF.records_for_build(_conversation_store().messages_for(project_id, limit=200), build_id)]
    except HTTPException:
        return []


def _refuses_shot_mark(*parts) -> bool:
    import json
    from . import shot_fix as SF
    return any(SF.carries_mark(text if isinstance(text, str) else json.dumps(text, ensure_ascii=False, default=str))
               for text in parts if text)


def _shot_mark_refused(request: Request) -> HTTPException:
    from . import shot_fix as SF
    return HTTPException(422, detail={'error': 'foreign_mark', 'message': SF.sentence('foreign_mark', _lang(request))})


def _shot_fix_followup(project_id: str, account_id: str, version_id: str, fingerprint: str, lang: str = 'he') -> str:
    """The followup that applies a stored fix: a reference to the SERVER's record of the round (this account's, this project's,
    read on this version), never the edits themselves."""
    from . import shot_fix as SF
    if SF.mode() == 'off':          # I-b: refused here, before the admission takes anything (an unknown value raises)
        raise HTTPException(409, detail={'error': 'shot_fix_off', 'message': SF.sentence('fix_off', lang)})
    record = SF.stored_fix(_conversation_store().messages_for(project_id, limit=200), account_id=account_id,
                           version_id=version_id, fingerprint=fingerprint)
    if record is None:
        raise HTTPException(409, detail={'error': 'shot_fix_not_found', 'message': SF.sentence('fix_not_found', lang)})
    return SF.followup_for(record, project_id=project_id)


@app.post('/api/v28/projects/{project_id}/readings/{draft_fingerprint}/approve')
def v28_reading_approve(project_id: str, draft_fingerprint: str, req: V28ReadingDecision, request: Request) -> dict:
    return _reading_decision(project_id, draft_fingerprint, req, request, approve=True)


@app.post('/api/v28/projects/{project_id}/readings/{draft_fingerprint}/discard')
def v28_reading_discard(project_id: str, draft_fingerprint: str, req: V28ReadingDecision, request: Request) -> dict:
    return _reading_decision(project_id, draft_fingerprint, req, request, approve=False)


def _version_repository(key: str, version_id: str) -> dict:
    try:
        return _v28.engine.workspace.get(project_id=key, version_id=version_id).repository()
    except KeyError:
        raise HTTPException(404, 'version not found')


@app.post('/api/v28/projects/{project_id}/versions/{version_id}/visual-edit/locate')
def v28_visual_locate(project_id: str, version_id: str, req: V28LocateRequest, request: Request) -> dict:
    """Where is the element the person picked? Deterministic and free."""
    from .visual_edit import SelectionInvalid, locate
    _, key = _owner(project_id, request)
    try:
        return locate(_version_repository(key, version_id), req.selection)
    except SelectionInvalid as exc:
        raise HTTPException(422, detail={'error': 'selection_invalid', 'message': str(exc)}) from exc


def _visual_followup(project_id: str, account_id: str, key: str, version_id: str, req) -> tuple[str, dict]:
    from .attachments import AttachmentError, public
    from .visual_edit import SelectionInvalid, choose, compose_followup, locate
    target = selection = None
    located = None
    if req.target:
        try:
            located = locate(_version_repository(key, version_id), req.target.get('selection') or {})
            target = choose(located, req.target.get('candidate'))
            selection = located['selection']
        except SelectionInvalid as exc:
            # Never change a guessed element: the person picks a candidate or describes it.
            raise HTTPException(409, detail={'error': 'target_ambiguous', 'message': str(exc),
                                             'locate': {k: located[k] for k in ('status', 'candidates', 'anchor')}
                                             if located else None}) from exc
    attachments = []
    if req.attachment_ids:
        try:
            attachments = [public(a) for a in _attachments().many(project_id=project_id, account_id=account_id,
                                                                  ids=req.attachment_ids)]
        except AttachmentError as exc:
            raise HTTPException(exc.status, detail={'error': exc.code, 'message': str(exc)}) from exc
    followup = compose_followup(req.followup, target=target, selection=selection, attachments=attachments)
    return followup, {'target': {'file': target['file'], 'line': target['line']} if target else None,
                      'anchor': located['anchor'] if located else None,
                      'attachments': [a['id'] for a in attachments],
                      'image_analysis': 'NOT_ANALYZED' if attachments else None}


@app.post('/api/v28/projects/{project_id}/rollback')
def v28_rollback(project_id: str, req: V28RollbackRequest, request: Request) -> dict:
    """M4D: references durable history only -- workspace.restore() re-commits
    the exact stored repository of `target_version_id` as a new version;
    nothing is regenerated."""
    _require_durable_backend('Natural-language product modification')
    key = _modification_key(project_id, request)
    try:
        return PostgresModificationRepository(_v28_pool).rollback(
            key, target_version_id=req.target_version_id, workspace=_v28.engine.workspace,
            spec_repo=PostgresSpecRepository(_v28_pool), message=req.message,
        )
    except KeyError:
        raise HTTPException(404, 'target version not found')


@app.get('/api/v28/capabilities')
def v28_capability_truth(request: Request) -> dict:
    try:
        _v28.account(_v28_bearer(request))
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    return {
        'truth_model': 'REAL_EXECUTION_OR_EXPLICIT_FAILURE',
        'status_vocabulary': [status.value for status in CapabilityStatus],
        'capabilities': _capability_truth_rows(),
    }

@app.get('/api/v28/providers/status')
def v28_provider_status(request: Request) -> dict:
    try:
        _v28.account(_v28_bearer(request))
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    return {
        'providers': _integrations_v28.catalog(),
        'public_launch_blockers': _integrations_v28.blockers(),
        'note': 'configured does not imply live_verified',
    }


@app.get('/api/v28/owner/alerts')
def v28_owner_alerts(request: Request) -> dict:
    """The owner's banner (omni_prod/credit_alert.py): providers that are out of credit now, and the early warning from the
    recorded Anthropic spend against the balance the owner entered, and the count of subscription rows whose billing cycle is
    ahead of the database's month (or that the check could not run). The founder account only, as the cost report: any other
    signed-in account gets 403 before anything is read, no session gets 401."""
    try:
        account = _v28.account(_v28_bearer(request))
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    if not _founder(account.id):
        raise HTTPException(403, 'These alerts are for the owner account only.')
    if _v28_pool is None:
        raise HTTPException(503, detail={'error': 'durable_backend_required'})
    from .credit_alert import active_alerts
    return {'alerts': active_alerts(_v28_pool)}


@app.post('/api/v28/providers/replicate/check')
@app.get('/api/v28/providers/replicate/check')
def v28_replicate_check(request: Request) -> dict:
    try:
        _v28.account(_v28_bearer(request))
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    from .providers.replicate_connection import check_replicate_connection
    return check_replicate_connection(os.environ)

class ReplicateImageTestRequest(BaseModel):
    confirmed: bool = False


def _replicate_image_test_context(request):
    try:
        account = _v28.account(_v28_bearer(request))
    except PermissionError as exc:
        raise HTTPException(401, 'Sign in to 148AI first') from exc
    if os.getenv('VERCEL_ENV') != 'preview':
        raise HTTPException(403, 'Image test is available only in Preview')
    store = getattr(_v28.engine.workspace, 'storage', None)
    if _v28_pool is None or store is None:
        raise HTTPException(503, 'Durable database and artifact storage are required')
    from .providers.image_provider import PostgresSubmissionJournal
    from .providers.replicate_image_test import ReplicateImageTest
    return account.id, ReplicateImageTest(env=os.environ,
        journal=PostgresSubmissionJournal(_v28_pool), store=store)


@app.get('/r2-diagnostics', response_class=HTMLResponse)
def v28_r2_config_diagnostic(request: Request):
    _, service = _replicate_image_test_context(request)
    from .providers.replicate_image_test import r2_config_diagnostic
    import html
    import json
    payload = html.escape(json.dumps(r2_config_diagnostic(os.environ, service.store), indent=2))
    return HTMLResponse('<!doctype html><meta charset="utf-8"><title>148AI R2 diagnostic</title>'
        '<h1>148AI Preview: R2 configuration fingerprints</h1><pre>' + payload + '</pre>',
        headers={'Cache-Control': 'private, no-store'})


@app.post('/api/v28/providers/replicate/image-test')
def v28_replicate_image_test_start(req: ReplicateImageTestRequest, request: Request):
    from .model_policy import ModelPolicyViolation
    account_id, service = _replicate_image_test_context(request)
    # Cookies alone cannot authorize a cross-origin paid POST.
    if request.headers.get('origin') != str(request.base_url).rstrip('/'):
        raise HTTPException(403, 'Same-origin confirmation required')
    if not req.confirmed:
        raise HTTPException(400, 'Confirm the per-image maximum first')
    try:
        storage_check = service.check_storage(account_id)
        if not storage_check['verified']:
            raise HTTPException(503, 'בדיקת אחסון נכשלה (' + storage_check['operation'] + ': '
                + storage_check['category'] + '). לא נשלחה בקשה ליצירת תמונה ולא התחיל חיוב.')
        return service.start(account_id, confirmed=True)
    except HTTPException:
        raise
    except ModelPolicyViolation as exc:      # C32: the kill switch, said as such (nothing was sent, nothing billed)
        raise HTTPException(503, f'{exc}. No image request was sent.') from None
    except Exception:
        raise HTTPException(503, 'Image submission failed or is uncertain. Do not create another token; refresh test status.') from None


@app.get('/api/v28/providers/replicate/image-test')
def v28_replicate_image_test_status(request: Request):
    account_id, service = _replicate_image_test_context(request)
    try:
        return service.status(account_id)
    except Exception:
        raise HTTPException(503, 'Cannot retrieve the image test result; no new paid request was sent') from None


@app.get('/api/v28/providers/replicate/image-test/image')
def v28_replicate_image_test_image(request: Request):
    account_id, service = _replicate_image_test_context(request)
    try:
        data, mime = service.image(account_id)
        return Response(data, media_type=mime, headers={'Cache-Control': 'private, no-store'})
    except Exception:
        raise HTTPException(404, 'Verified image is not stored yet') from None


@app.get('/replicate-test', response_class=HTMLResponse)
def replicate_image_test_page():
    return HTMLResponse((_ASSET_DIR / 'replicate-test.html').read_text(encoding='utf-8'),
        headers={'Cache-Control': 'no-store'})


@app.get('/assets/replicate-test.js')
def replicate_image_test_js():
    return Response((_ASSET_DIR / 'replicate-test.js').read_text(encoding='utf-8'), media_type='application/javascript')


@app.get('/api/v28/projects/{project_id}/builds/{build_id}/capabilities')
def v28_build_capability_truth(project_id: str, build_id: str, request: Request) -> dict:
    token = _v28_bearer(request)
    try:
        _, internal_key = _v28.resolve_project_key(token=token, project_id=project_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    if _v28_pool is None:
        raise HTTPException(503, 'Capability build truth requires OMNI_CREATOR_PERSISTENCE=postgres')
    try:
        PostgresBuildRepository(_v28_pool).get_details(build_id, internal_project_id=internal_key)
    except KeyError:
        raise HTTPException(404, 'Build not found or access denied')
    records = PostgresCapabilityRepository(_v28_pool).list_requirements(build_id)
    return {
        'project_id': project_id,
        'build_id': build_id,
        'requirements': [
            _redact_truth_payload({
                'requirement_id': row.requirement_id,
                'capability_key': row.capability_key,
                'purpose': row.purpose,
                'required': row.required,
                'quantity': row.quantity,
                'constraints': dict(row.constraints),
                'dependency_ids': list(row.dependency_ids),
                'status': row.status,
                'selected_provider': row.selected_provider,
                'artifact_key': row.artifact_key,
                'verification': dict(row.verification or {}),
            })
            for row in records
        ],
    }

@app.get('/api/v28/m5/status')
def v28_m5_status(request: Request) -> dict:
    _signed_in(request)
    return _m5_status_payload()


def _db_identity_best_effort(conn) -> dict:
    """Identity is extra information: failing to read it must never change the schema verdict."""
    from .schema_manifest import db_identity
    try:
        return db_identity(conn)
    except Exception:
        return {}


def _schema_compatibility() -> dict:
    """Required (code) vs applied (database) migrations. Versions only, no data."""
    from .schema_manifest import REQUIRED_MIGRATION, REQUIRED_MIGRATION_NAME, compatibility
    out = {'required': REQUIRED_MIGRATION, 'required_name': REQUIRED_MIGRATION_NAME}
    if _v28_pool is None:
        return {**out, 'status': 'NOT_CONFIGURED', 'compatible': False}
    try:
        with _v28_pool.connection() as conn:
            exists = conn.execute("SELECT to_regclass('schema_migrations') IS NOT NULL").fetchone()[0]
            applied = sorted(int(r[0]) for r in conn.execute('SELECT version FROM schema_migrations').fetchall()) if exists else []
            identity = _db_identity_best_effort(conn)
    except Exception as exc:
        return {**out, 'status': 'UNREACHABLE', 'compatible': False, 'error': type(exc).__name__}
    return {**compatibility(applied), 'schema_migrations_present': bool(exists), **identity}


@app.get('/api/v28/deployment')
def v28_deployment() -> dict:
    """Post-deployment verification input (Continuous Verification P0.4): which
    commit this deployment runs, in which environment, and whether its database
    schema matches the code. No secrets, no customer data."""
    return {'source_commit': os.getenv('VERCEL_GIT_COMMIT_SHA') or os.getenv('OMNI_SOURCE_COMMIT') or None,
            'environment': os.getenv('VERCEL_ENV') or os.getenv('OMNI_ENV', 'development'),
            'branch': os.getenv('VERCEL_GIT_COMMIT_REF') or None,
            'schema': _schema_compatibility(),
            'rate_limits': _rate_limiter.health(),       # 2026-11-26: MIGRATION_MISSING names 047 (sign-in answers 503)
            # 72 step 0 (isolation): which database each candidate variable points to -- host:port/db only (hosts are
            # not secret, owner decision 2026-10-19), so a Preview can be checked against Production before switching.
            'database_candidates': _database_candidates()}


def _database_candidates() -> dict:
    from .isolation_check import DB_KEYS, db_identity
    out = {}
    # The Neon integrations also inject prefixed copies (DB2_ = 148ai-db-v2, GENAPP_ = generated apps).
    for key in DB_KEYS + ('DB2_DATABASE_URL', 'DB2_POSTGRES_URL', 'GENAPP_DATABASE_URL'):
        try:
            ident = db_identity(os.getenv(key))
        except ValueError:
            ident = 'unparseable'
        if ident:
            out[key] = ident
    return out

@app.get('/api/v28/integrations')
def v28_integrations(request: Request) -> dict:
    try:
        _v28.account(_v28_bearer(request))
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    return {'integrations': _integrations_v28.catalog(), 'public_launch_blockers': _integrations_v28.blockers(),
            'truth': 'configured means secret/config presence only; live_verified remains false until a harmless provider check succeeds'}

@app.get('/api/v28/company-os')
def v28_company_os(request: Request) -> dict:
    try:
        _v28.account(_v28_bearer(request))
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    payload = _v28.company_operating_system()
    payload['brand'] = {'name': '148AI', 'domain': '148ailabs.com', 'tagline': 'Build Anything.'}
    payload['pricing'] = _v28.pricing()
    payload['brand_readiness'] = brand_readiness(logo_pack_present=(_ASSET_DIR/'brand'/'148ai-logo-128.png').exists()).to_dict()
    payload['launch_readiness'] = launch_readiness_payload(logo_pack_present=(_ASSET_DIR/'brand'/'148ai-logo-128.png').exists())
    return payload

@app.post('/api/v28/projects/{project_id}/live-build')
def v28_live_build(project_id: str, req: V27BuildRequest, request: Request) -> dict:
    _reject_legacy_sync_build()
    token = _v28_bearer(request)
    usage_decision = None
    try:
        account, key = _v28.resolve_project_key(token=token, project_id=project_id)
        brain = _v28.brain.decide(req.prompt, target_markets=tuple(req.target_markets))
        kinds = {x.kind.value for x in brain.creative.requests}
        if {'video', 'model3d', 'music'} & kinds:
            cost_class, credits = CostClass.HEAVY, 400
        elif {'image', 'audio', 'voice', 'texture'} & kinds:
            cost_class, credits = CostClass.ADVANCED, 140
        else:
            cost_class, credits = CostClass.STANDARD, 60
        usage_decision = _v28.authorize_live_usage(token=token, project_id=project_id, cost_class=cost_class.value, credits=credits)
        if not usage_decision.allowed:
            raise HTTPException(402, usage_decision.reason)
        evidence = _v28._evidence_for(key)
        rights = _v28.rights.assess(req.prompt, target_markets=tuple(req.target_markets), evidence=evidence,
            synthetic_person_media=bool(brain.rights.required_disclosures))
        engine, gateway = _live_components()
        result = engine.build(req.prompt)
        quality = assess_repository(spec=result.spec, repository=result.repository, minimum_score=int(os.getenv('OMNI_MIN_QUALITY_SCORE', '80')))
        security = hostile_repository_scan(result.repository)
        repo = dict(result.repository)
        repo.update(_v28.brain.creative.repository_files(brain.creative))
        repo.update(_v28.rights.repository_files(rights, original_prompt=req.prompt))
        plan = _v28.subscriptions.plan_for(account.id)
        repo = _v28.branding.decorate_repository(repo, plan=plan.code, project_id=project_id,
            requested_visible=_v28._project_brand_visible.get(key), white_label_name=_v28._project_white_label.get(key))
        version = _v28.engine.workspace.commit(project_id=key, repository=repo, message='V28 148AI live autonomous build')
        _v28._rights_assessment[key] = rights; _v28._rights_prompt[key] = req.prompt; _v28._rights_markets[key] = tuple(req.target_markets)
        usage = _v28.consume_live_usage(token=token, project_id=project_id, decision=usage_decision)
    except HTTPException:
        raise
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(503, str(exc)[:1000]) from exc
    return {
        'mode': '148ai-v28-live-autonomous', 'status': result.status,
        'release_ready': result.status == 'ready' and quality.passed and security.passed and rights.publish_allowed,
        'project_id': project_id, 'owner_id': account.id, 'version_id': version.id, 'checksum': version.checksum, 'file_count': len(repo),
        'repair_rounds': result.repair_rounds, 'brain': brain.to_dict(), 'rights': rights.to_dict(), 'quality': quality.to_dict(),
        'security': security.to_dict(), 'usage': usage,
        'truth': 'Requires configured model + sandbox and fails closed if absent. Provider usage is pre-authorized by plan budget.'
    }

@app.get('/hosted/v28/{deployment_id}', response_class=HTMLResponse)
def v28_hosted_page(deployment_id: str) -> str:
    try:
        snap = _v28.engine.deployment(deployment_id); repo = _v28.engine.deployed_repository(deployment_id)
    except KeyError as exc:
        raise HTTPException(404, 'deployment not found') from exc
    return repo.get('index.html', f'<h1>{snap.project_id}</h1>')

@app.post('/runtime/v28/{deployment_id}/register')
def v28_runtime_register(deployment_id: str, req: RuntimeRegisterRequest) -> dict:
    try:
        role, issued = _v28.engine.runtime(deployment_id).register(email=req.email, credential=req.password)
    except KeyError as exc:
        raise HTTPException(404, 'deployment not found') from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {'role': role, 'token': issued}

@app.post('/runtime/v28/{deployment_id}/login')
def v28_runtime_login(deployment_id: str, req: RuntimeLoginRequest) -> dict:
    try:
        role, issued = _v28.engine.runtime(deployment_id).login(email=req.email, credential=req.password)
    except KeyError as exc:
        raise HTTPException(404, 'deployment not found') from exc
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc
    return {'role': role, 'token': issued}

@app.get('/runtime/v28/{deployment_id}/data/{collection}')
def v28_runtime_list(deployment_id: str, collection: str, request: Request) -> dict:
    token = _runtime_bearer(request)
    try:
        return {'items': _v28.engine.runtime(deployment_id).list(token=token, collection=collection)}
    except KeyError as exc:
        raise HTTPException(404, 'deployment not found') from exc
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc

@app.post('/runtime/v28/{deployment_id}/data/{collection}')
def v28_runtime_create(deployment_id: str, collection: str, req: RuntimeDataRequest, request: Request) -> dict:
    token = _runtime_bearer(request)
    try:
        return _v28.engine.runtime(deployment_id).create(token=token, collection=collection, payload=req.payload)
    except KeyError as exc:
        raise HTTPException(404, 'deployment not found') from exc
    except PermissionError as exc:
        raise HTTPException(401, str(exc)) from exc

@app.websocket('/runtime/v28/{deployment_id}/ws')
async def v28_runtime_ws(websocket: WebSocket, deployment_id: str, token: str = ''):
    try:
        claims = _v28.engine.runtime(deployment_id).websocket_authorize(token)
    except Exception:
        await websocket.close(code=4401); return
    await websocket.accept(); await websocket.send_json({'authenticated': True, 'role': claims.role, 'deployment_id': deployment_id, 'brand': '148AI'})
    try:
        while True:
            payload = await websocket.receive_json(); await websocket.send_json({'echo': payload, 'deployment_id': deployment_id})
    except WebSocketDisconnect:
        return

# Public brand assets, safe whitelist only.
_BRAND_DIR = Path(__file__).resolve().parent / 'assets' / 'brand'
@app.get('/brand/{asset_name}')
def v28_brand_asset(asset_name: str):
    allowed = {'148ai-logo-1024.png','148ai-logo-512.png','148ai-logo-256.png','148ai-logo-128.png','148ai-logo-64.png','148ai-watermark-256.png','148ai-app-icon-512.png','148ai-favicon-64.png'}
    if asset_name not in allowed:
        raise HTTPException(404, 'brand asset not found')
    return Response((_BRAND_DIR / asset_name).read_bytes(), media_type='image/png', headers={'Cache-Control': 'public,max-age=86400'})
