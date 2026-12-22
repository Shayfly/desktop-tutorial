"""M5-UX01: plan + quote preview shown to the creator before any paid work.

Compiles (and durably saves) the next Build Contract revision for a prompt,
then reports what 148AI understood, which capabilities and infrastructure the
product needs, the conservative cost authorization and every named blocker.
Nothing here reserves credits, calls a model provider or enqueues work: the
creator confirms first, then POST .../builds runs with this build_contract_id.
"""
from __future__ import annotations

import inspect
import logging
from typing import Any, Callable, Mapping

from .build_contract import BuildContractStatus
from .build_contract_repository import BuildContractConflict
from .customer_views import unpriced_capabilities
from .build_cost_plan import CostQuoteUnknown
from .qa_budget import QABudgetDenied
from .capability_worker import DEFAULT_NATIVE_BUILD_CAPABILITIES


def _infra_rows(contract, readiness: Mapping[str, Any]) -> list[dict]:
    kinds = dict((readiness or {}).get("kinds") or {})
    rows = []
    for requirement in contract.infrastructure:
        if getattr(requirement, "connection_mode", "") == "SELF_CONTAINED":
            # Embedded in the generated app (decision 2026-10-07 #27): nothing to
            # provision; verified only by the app's tests and preview acceptance.
            rows.append({
                "kind": requirement.kind, "purpose": requirement.purpose, "required": requirement.required,
                "readiness": "SELF_CONTAINED",
                "reason": "embedded in the generated app; verified only by its tests and preview acceptance",
            })
            continue
        state = kinds.get(requirement.kind) or {"status": "NOT_CONFIGURED", "reason": "no readiness reported"}
        rows.append({
            "kind": requirement.kind, "purpose": requirement.purpose, "required": requirement.required,
            "readiness": state.get("status"), "reason": state.get("reason"),
        })
    return rows


def _not_required(contract) -> list[dict]:
    """Infrastructure kinds this product did not ask for (demand-driven)."""
    from .infrastructure_registry import INFRASTRUCTURE_KINDS
    present = {r.kind for r in contract.infrastructure}
    return [{"kind": k, "status": "NOT_REQUIRED", "reason": "the product does not require it; not part of this build"}
            for k in INFRASTRUCTURE_KINDS if k not in present]


PLAN_SAVE_ATTEMPTS = 3
_log = logging.getLogger(__name__)


class PlanBusy(RuntimeError):
    """Every attempt to save the next contract revision lost to a concurrent request (2026-12-21)."""


def _compile_and_save(architect, repository, project_id: str, prompt: str):
    """Read the latest revision, compile the next one and save it. A concurrent request for the same project can
    save that version first: only BuildContractConflict is retried (re-read, recompile), at most PLAN_SAVE_ATTEMPTS
    times; any other error propagates unchanged, and the last conflict becomes PlanBusy."""
    for attempt in range(1, PLAN_SAVE_ATTEMPTS + 1):
        latest = repository.latest(project_id)
        next_version = 1 if latest is None else latest.contract_version + 1
        contract = architect.compile(prompt, project_id=project_id, contract_version=next_version)
        try:
            repository.save(contract)
            return contract
        except BuildContractConflict as exc:
            _log.info('plan_contract_conflict project=%s attempt=%d/%d', project_id, attempt, PLAN_SAVE_ATTEMPTS)
            if attempt == PLAN_SAVE_ATTEMPTS:
                raise PlanBusy('the plan is being updated by another request') from exc
    raise AssertionError('unreachable')  # pragma: no cover


def build_plan_preview(
    *,
    architect,
    repository,
    project_id: str,
    prompt: str,
    economics: Callable[..., Any],
    durable_backend: bool,
    infrastructure_readiness: Mapping[str, Any],
    image_readiness: Mapping[str, Any],
    authorize_quote: Callable[[Any], Any] | None = None,
) -> dict:
    contract = _compile_and_save(architect, repository, project_id, prompt)

    capabilities = [
        {"key": r.key, "purpose": r.purpose, "required": r.required,
         "executed_by": "build pipeline" if r.key in DEFAULT_NATIVE_BUILD_CAPABILITIES else "external provider"}
        for r in contract.capability_plan.requirements
    ]
    infrastructure = _infra_rows(contract, infrastructure_readiness)

    # The quote is computed for admission parity, but its numbers are internal
    # unit economics and never returned (decision 2026-10-07 #29): the customer
    # sees only whether the build can be priced/authorized and why not.
    quote, quote_error, quote_error_code = None, None, None
    quote_error_detail = ''
    missing_quote_keys: list[str] = []
    try:
        # Contract-aware cost plan (LLM + capabilities + infrastructure) when the
        # callable accepts the contract; zero-argument callables are legacy.
        quote = economics(contract) if inspect.signature(economics).parameters else economics()
        # Advisory only: admission rechecks under lock. A priced quote is not
        # proof that the customer's remaining allowance can cover its reserve.
        if authorize_quote is not None:
            decision = authorize_quote(quote)
            if not decision.allowed:
                # 79: keep the subscription's own reason (credits / plan size / build budget) for the banner
                raise PermissionError(str(getattr(decision, 'reason', '') or 'remaining allowance cannot cover the build reservation'))
    except CostQuoteUnknown as exc:
        names = unpriced_capabilities(exc.unknown)
        missing_quote_keys = list(dict.fromkeys(names))
        quote_error = ("A required capability is not available yet: " + ", ".join(names)) if names else \
            "A required capability is not available yet."
        quote_error_code = "cost_quote_unknown"
    except QABudgetDenied as exc:
        # INTERNAL_QA is an auditable founder-only staging entitlement. A
        # per-build/total ceiling is NOT a subscription-plan restriction.
        # Preserve its actionable reason rather than a misleading upsell.
        quote_error, quote_error_code = str(exc), "qa_budget_denied"
    except PermissionError as exc:
        quote_error, quote_error_code = "This build is not available on your current plan.", "plan_cannot_authorize_cost"
        # 79: only a reason from the closed list travels on; anything else (e.g. internal margin text) is dropped,
        # because unit economics are never returned (decision 2026-10-07 #29).
        from .build_readiness import PLAN_REASONS
        quote_error_detail = str(exc) if str(exc) in PLAN_REASONS else ""

    blockers: list[dict] = []
    if not durable_backend:
        blockers.append({"code": "durable_backend_not_configured",
                         "message": "Building needs the durable backend (PostgreSQL + S3 workspace) on this server."})
    for row in infrastructure:
        if row["required"] and row["readiness"] not in {"LIVE", "PARTIAL", "SELF_CONTAINED"}:
            blockers.append({"code": f"infrastructure_{row['kind']}_{str(row['readiness']).lower()}",
                             "message": f"{row['kind']}: {row['reason']}"})
    needs_image = any(c["key"] == "media.image.generate" and c["required"] for c in capabilities)
    if needs_image and (image_readiness or {}).get("status") != "PARTIAL":
        blockers.append({"code": f"image_provider_{str((image_readiness or {}).get('status', 'NOT_CONFIGURED')).lower()}",
                         "message": f"Product icon generation: {(image_readiness or {}).get('reason', 'not configured')}"})
    if quote_error:
        blockers.append({"code": quote_error_code, "message": quote_error, "detail": quote_error_detail,
                         "capability_keys": missing_quote_keys if quote_error_code == "cost_quote_unknown" else []})
    elif quote is None:
        # An absent economics quote is UNKNOWN, never authorization to build.
        blockers.append({"code": "cost_quote_unavailable", "message": "No verified build quote is available."})

    ready = contract.status == BuildContractStatus.READY
    admissible = ready and not blockers and quote is not None
    return {
        "build_contract_id": contract.id,
        "contract_version": contract.contract_version,
        "contract_fingerprint": contract.contract_fingerprint,
        "status": contract.status.value,
        "product": {
            "title": contract.product_spec.title, "summary": contract.product_spec.summary,
            "family": contract.product_family, "target": contract.target, "release_target": contract.release_target,
            "user_roles": list(contract.user_roles), "data_requirements": list(contract.data_requirements),
            "required_integrations": list(contract.required_integrations),
        },
        "capabilities": capabilities,
        # Michael 2026-11-14 (b3): the media the build will make, from the contract itself -- the plan's goal line is
        # free text written by the intake model and dropped the butcher's hero image; this list cannot.
        "media": [{"key": r.key, "purpose": r.purpose, "required": r.required,
                   "subject": str((r.constraints or {}).get("subject") or ""),
                   "aspect_ratio": str((r.constraints or {}).get("aspect_ratio") or "")}
                  for r in contract.capability_plan.requirements if r.key.startswith("media.")],
        "infrastructure": infrastructure,
        "infrastructure_not_required": _not_required(contract),
        "clarification_questions": [q.to_dict() for q in contract.unresolved_questions],
        "build_authorization": ("PRICED" if quote is not None else
                         "UNKNOWN" if quote_error_code in {"cost_quote_unknown", None} else "NOT_AUTHORIZED"),
        "execution_readiness": "ADMISSIBLE_NOW" if admissible else (
            "BLOCKED_REQUIREMENTS" if not ready else
            "BLOCKED_PROVIDER_OR_QUOTE" if quote_error_code == "cost_quote_unknown" or (quote is None and quote_error is None) else
            "BLOCKED_BUDGET" if quote_error_code == "qa_budget_denied" else "BLOCKED"),
        "unavailable_requirements": [{"key": key, "purpose": next((c["purpose"] for c in capabilities if c["key"] == key), key)}
                       for key in missing_quote_keys],
        "blockers": blockers,
        "can_build": admissible,
        "paid_work_started": False,
        "truth_note": ("Readiness PARTIAL means configured but not yet proven for this project. "
                       "Nothing is charged until you start the build."),
    }
