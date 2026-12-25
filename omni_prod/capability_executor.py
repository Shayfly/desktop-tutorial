from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
import hashlib
import logging
from typing import Mapping

from .artifact_keys import build_capability_artifact_key
from .capabilities import CapabilityPlan, CapabilityRequirement
from .capability_verification import (
    ArtifactVerificationError, verify_capability_artifact, verify_capability_artifact_stream,
)
from .provider_contracts import CapabilityArtifact, ProviderQuote, ProviderTaskHandle

_LOG = logging.getLogger(__name__)


class CapabilityExecutionError(RuntimeError):
    pass


class CapabilityProviderFailure(CapabilityExecutionError):
    """The provider refused or failed the request, with a named, customer-honest reason (not an internal executor error)."""


class CapabilityOutcomeUnknown(CapabilityProviderFailure):
    """A paid request may have reached the provider and its outcome is unknown (a lost response, a 5xx). A REQUIRED
    requirement stays RUNNING, as when the raw transport error escaped: its paid attempt keeps its identity checks on a
    resume (no replacement provider, no second paid call)."""


# Written to the requirement's verification when its provider stayed rate limited through every bounded retry
# (providers/image_provider.py). Nothing was created or paid: the capability is unavailable for this build, not broken.
DEGRADED_RATE_LIMITED = "provider_rate_limited"

# The statuses in which an earlier run of the same build already went on WITHOUT an optional requirement. A resumed build
# leaves it out again: nothing is asked or paid a second time, and its row (with the reason) stays as it was written.
OPTIONAL_LEFT_OUT = frozenset({"FAILED", "CANCELLED", "BLOCKED", "SKIPPED", "NOT_CONFIGURED"})


def optional_provider_failure(requirement, exc: Exception) -> CapabilityProviderFailure | None:
    """The named failure of an OPTIONAL requirement whose provider call raised an error of its own: the build goes on without it, as it does when the
    provider answers "failed". None (the error goes on as it is) for a required one, for this module's own errors, and for the spend switch, which
    is a decision about the whole build. Whether a request was charged may be unknown: the row ends FAILED, so it is never asked again
    (OPTIONAL_LEFT_OUT), and a cap counts it (build_image_spend)."""
    from .model_policy import ModelPolicyViolation
    from .providers.image_provider import ProviderRateLimited
    if requirement.required or isinstance(exc, (CapabilityExecutionError, ModelPolicyViolation, ProviderRateLimited)):
        return None
    return CapabilityOutcomeUnknown(f"{type(exc).__name__}: {str(exc)[:400]}")


class CapabilityRateLimited(CapabilityExecutionError):
    """The provider answered 429 to every bounded try of the submit (production 2026-12-02: ProviderRateLimited escaped
    as a RuntimeError, skipped this module's handling and ended the build as worker_exception). The requirement ends
    FAILED and degraded; the build goes on without that image, and the customer is told."""

    def __init__(self, message: str, *, provider: str, retry_after_seconds: int | None) -> None:
        super().__init__(message)
        self.provider, self.retry_after_seconds = provider, retry_after_seconds


@dataclass(frozen=True)
class CapabilityExecutionAssignment:
    provider: str
    quote: ProviderQuote


@dataclass(frozen=True)
class CapabilityExecutionSummary:
    build_id: str
    status: str
    artifacts: tuple[CapabilityArtifact, ...]
    failed_requirements: tuple[str, ...]
    degraded_requirements: tuple[str, ...] = ()      # failed because the provider stayed rate limited; not blocking


def _topological_requirements(plan: CapabilityPlan) -> tuple[CapabilityRequirement, ...]:
    by_id = {r.id: r for r in plan.requirements}
    indegree = {r.id: 0 for r in plan.requirements}
    children: dict[str, list[str]] = {r.id: [] for r in plan.requirements}
    for requirement in plan.requirements:
        for dependency_id in requirement.dependency_ids:
            if dependency_id not in by_id:
                raise CapabilityExecutionError(
                    f"requirement {requirement.id} depends on missing {dependency_id}"
                )
            indegree[requirement.id] += 1
            children[dependency_id].append(requirement.id)
    ready = sorted(key for key, value in indegree.items() if value == 0)
    ordered: list[CapabilityRequirement] = []
    while ready:
        current = ready.pop(0)
        ordered.append(by_id[current])
        for child in sorted(children[current]):
            indegree[child] -= 1
            if indegree[child] == 0:
                ready.append(child)
                ready.sort()
    if len(ordered) != len(plan.requirements):
        raise CapabilityExecutionError("capability plan contains a dependency cycle")
    return tuple(ordered)


class CapabilityExecutor:
    def __init__(
        self,
        *,
        provider_registry,
        repository,
        artifact_store,
        worker_id: str,
        lease_seconds: int = 60,
        max_polls: int = 60,
        max_artifact_bytes: int = 512 * 1024 * 1024,
    ) -> None:
        if not worker_id.strip():
            raise ValueError("worker_id must not be empty")
        if lease_seconds < 1 or max_polls < 1 or max_artifact_bytes < 1:
            raise ValueError("lease_seconds, max_polls and max_artifact_bytes must be >= 1")
        self.provider_registry = provider_registry
        self.repository = repository
        self.artifact_store = artifact_store
        self.worker_id = worker_id
        self.lease_seconds = lease_seconds
        self.max_polls = max_polls
        self.max_artifact_bytes = max_artifact_bytes

    @staticmethod
    def _idempotency_key(build_id: str, requirement: CapabilityRequirement, assignment: CapabilityExecutionAssignment,
                         namespace: str | None = None) -> str:
        source = f"{build_id}\0{requirement.id}\0{assignment.provider}\0{assignment.quote.pricing_version}"
        if namespace is not None:
            # A synchronous paid submission can lose its response. A new model
            # or quote must hit the same attempt and its original identity check.
            source = f"{build_id}\0{requirement.id}\0{namespace}"
        return "cap_" + hashlib.sha256(source.encode("utf-8")).hexdigest()

    def _requirement_row(self, build_id: str, requirement_id: str) -> dict:
        rows = self.repository.requirements(build_id=build_id)
        for row in rows:
            if row["requirement_id"] == requirement_id:
                return row
        raise KeyError(f"capability requirement not found: {requirement_id}")

    def _transition_requirement(
        self,
        *,
        build_id: str,
        requirement_id: str,
        expected: str,
        target: str,
        **kwargs,
    ) -> bool:
        return self.repository.transition(
            build_id=build_id,
            requirement_id=requirement_id,
            expected=expected,
            target=target,
            **kwargs,
        )

    @staticmethod
    def _file_chunks(path: Path, *, chunk_size: int = 1024 * 1024):
        with path.open("rb") as source:
            while True:
                chunk = source.read(chunk_size)
                if not chunk:
                    break
                yield chunk

    def _persist_payload(
        self,
        *,
        build_id: str,
        project_id: str,
        requirement: CapabilityRequirement,
        provider_name: str,
        payload,
    ) -> tuple[CapabilityArtifact, dict]:
        key = build_capability_artifact_key(
            project_id=project_id,
            build_id=build_id,
            requirement_id=requirement.id,
            filename=payload.filename,
        )

        if payload.file_path is not None:
            source_path = Path(payload.file_path)
            if not source_path.is_file():
                raise CapabilityExecutionError(
                    f"provider artifact file does not exist: {source_path}"
                )
            digest_state = hashlib.sha256()
            size = 0
            for chunk in self._file_chunks(source_path):
                size += len(chunk)
                if size > self.max_artifact_bytes:
                    raise ArtifactVerificationError(
                        f"artifact exceeds maximum size of {self.max_artifact_bytes} bytes"
                    )
                digest_state.update(chunk)
            digest = digest_state.hexdigest()
            expected = CapabilityArtifact(
                artifact_key=key,
                mime_type=payload.mime_type,
                sha256=digest,
                size_bytes=size,
                provider=provider_name,
                capability_key=requirement.key,
                metadata=dict(payload.metadata),
                provenance=dict(payload.provenance),
            )
            verification = verify_capability_artifact_stream(
                expected,
                self._file_chunks(source_path),
                max_size_bytes=self.max_artifact_bytes,
            )
            put_file = getattr(self.artifact_store, "put_file", None)
            if not callable(put_file):
                raise CapabilityExecutionError(
                    "artifact store does not support streaming put_file for file-backed provider payload"
                )
            try:
                stored = put_file(source_path, key)
                if getattr(stored, "sha256", digest) != digest or getattr(stored, "size", size) != size:
                    raise CapabilityExecutionError(f"artifact store integrity mismatch: {key}")
            except KeyError:
                iter_bytes = getattr(self.artifact_store, "iter_bytes", None)
                if not callable(iter_bytes):
                    raise CapabilityExecutionError(
                        "artifact store cannot stream-verify an existing large artifact"
                    )
                verify_capability_artifact_stream(
                    expected,
                    iter_bytes(key, max_size_bytes=self.max_artifact_bytes),
                    max_size_bytes=self.max_artifact_bytes,
                )
        else:
            data = bytes(payload.data or b"")
            digest = hashlib.sha256(data).hexdigest()
            expected = CapabilityArtifact(
                artifact_key=key,
                mime_type=payload.mime_type,
                sha256=digest,
                size_bytes=len(data),
                provider=provider_name,
                capability_key=requirement.key,
                metadata=dict(payload.metadata),
                provenance=dict(payload.provenance),
            )
            verification = verify_capability_artifact(
                expected,
                data,
                max_size_bytes=self.max_artifact_bytes,
            )
            try:
                stored = self.artifact_store.put_bytes(key, data)
                if getattr(stored, "sha256", digest) != digest or getattr(stored, "size", len(data)) != len(data):
                    raise CapabilityExecutionError(f"artifact store integrity mismatch: {key}")
            except KeyError:
                # Retry after a crash may encounter an immutable object written by
                # the previous worker. Reuse only if the stored bytes verify.
                existing = self.artifact_store.get_bytes(key)
                if bytes(existing) != data:
                    raise CapabilityExecutionError(f"artifact key collision with different bytes: {key}")

        return expected, {
            "verified": verification.verified,
            "checks": list(verification.checks),
            "sha256": verification.sha256,
            "size_bytes": verification.size_bytes,
            "artifact_key": key,                      # #324: each artifact names its own key
            "mime_type": payload.mime_type,
        }

    def _execute_one(
        self,
        *,
        build_id: str,
        project_id: str,
        requirement: CapabilityRequirement,
        assignment: CapabilityExecutionAssignment,
        now: float,
    ) -> tuple[CapabilityArtifact, ...]:
        if assignment.provider != assignment.quote.provider:
            raise CapabilityExecutionError("assignment provider/quote provider mismatch")
        if assignment.quote.capability_key != requirement.key:
            raise CapabilityExecutionError("assignment quote capability mismatch")

        provider = self.provider_registry.get(assignment.provider)
        idempotency_key = self._idempotency_key(
            build_id, requirement, assignment, getattr(provider, "execution_idempotency_namespace", None)
        )
        attempt = self.repository.ensure_execution_attempt(
            attempt_id="att_" + hashlib.sha256(idempotency_key.encode()).hexdigest()[:24],
            build_id=build_id,
            requirement_id=requirement.id,
            provider=assignment.provider,
            pricing_version=assignment.quote.pricing_version,
            idempotency_key=idempotency_key,
        )
        if attempt["status"] == "SUCCEEDED":
            return ()
        if attempt["status"] in {"FAILED", "CANCELLED"}:
            raise CapabilityExecutionError(
                f"provider attempt is terminal: {attempt['status']} for {requirement.id}"
            )
        if not self.repository.claim_execution_attempt(
            idempotency_key,
            worker_id=self.worker_id,
            now=now,
            lease_seconds=self.lease_seconds,
        ):
            raise CapabilityExecutionError(f"provider execution lease unavailable: {requirement.id}")

        attempt = self.repository.execution_attempt(idempotency_key)
        provider_task_id = attempt.get("provider_task_id")
        if provider_task_id is None:
            # The external submit MUST receive the same durable idempotency key
            # on every retry. A process death after this line but before the
            # handle write is therefore recoverable without duplicate spend for
            # providers truthfully marked durable-idempotent.
            if getattr(provider, "paid_external", False):
                if not getattr(provider, "durable_idempotency", False):
                    raise CapabilityExecutionError("paid provider lacks durable idempotency")
                if not getattr(provider, "durable_result_retrieval", False):
                    raise CapabilityExecutionError("paid provider lacks durable result retrieval")
            from .providers.image_provider import ProviderRateLimited
            try:
                handle = provider.submit(requirement, idempotency_key=idempotency_key)
            except ProviderRateLimited as exc:
                # the provider rejected the submit before creating anything: the attempt ends here, said loudly
                self.repository.transition_execution_attempt(
                    idempotency_key, expected=self.repository.execution_attempt(idempotency_key)["status"],
                    target="FAILED", worker_id=self.worker_id)
                raise CapabilityRateLimited(
                    f"{assignment.provider} stayed rate limited through every retry for {requirement.id}",
                    provider=assignment.provider, retry_after_seconds=exc.retry_after_seconds) from exc
            except (RuntimeError, OSError) as exc:      # AmbiguousSubmission is one: an earlier worker's request may have been charged
                named = optional_provider_failure(requirement, exc)
                if named is None:
                    raise
                raise named from exc
            if handle.idempotency_key != idempotency_key or handle.provider != assignment.provider:
                raise CapabilityExecutionError("provider returned inconsistent durable handle")
            self.repository.record_provider_handle(
                idempotency_key,
                provider_task_id=handle.provider_task_id,
                worker_id=self.worker_id,
            )
        else:
            handle = ProviderTaskHandle(
                provider=assignment.provider,
                provider_task_id=provider_task_id,
                capability_requirement_id=requirement.id,
                idempotency_key=idempotency_key,
            )

        current_status = self.repository.execution_attempt(idempotency_key)["status"]
        state = None
        for _ in range(self.max_polls):
            try:
                state = provider.poll(handle)
            except (RuntimeError, OSError) as exc:
                named = optional_provider_failure(requirement, exc)
                if named is None:
                    raise
                raise named from exc
            if state.terminal:
                break
            if current_status == "SUBMITTED":
                self.repository.transition_execution_attempt(
                    idempotency_key,
                    expected="SUBMITTED",
                    target="RUNNING",
                    worker_id=self.worker_id,
                )
                current_status = "RUNNING"
        if state is None or not state.terminal:
            raise CapabilityExecutionError(f"provider task did not finish within poll budget: {requirement.id}")
        if state.status != "SUCCEEDED":
            current_status = self.repository.execution_attempt(idempotency_key)["status"]
            self.repository.transition_execution_attempt(
                idempotency_key,
                expected=current_status,
                target="FAILED" if state.status == "FAILED" else "CANCELLED",
                worker_id=self.worker_id,
            )
            raise CapabilityExecutionError(
                f"{state.error_code or state.status}: {state.error_message or 'provider execution failed'}"
            )

        try:
            result = provider.collect(handle)
        except (RuntimeError, OSError) as exc:
            named = optional_provider_failure(requirement, exc)
            if named is None:
                raise
            raise named from exc
        artifacts: list[CapabilityArtifact] = []
        verification_items: list[dict] = []
        try:
            # A provider-supplied CapabilityArtifact is evidence, not trust.
            # Verify the declared bytes from platform-owned storage before it
            # can contribute to a VERIFIED requirement.
            for artifact in result.artifacts:
                if artifact.provider != assignment.provider or artifact.capability_key != requirement.key:
                    raise CapabilityExecutionError("provider artifact identity mismatch")
                if hasattr(self.artifact_store, "iter_bytes"):
                    verification = verify_capability_artifact_stream(
                        artifact, self.artifact_store.iter_bytes(artifact.artifact_key),
                        max_size_bytes=self.max_artifact_bytes,
                    )
                else:
                    verification = verify_capability_artifact(
                        artifact, self.artifact_store.get_bytes(artifact.artifact_key),
                        max_size_bytes=self.max_artifact_bytes,
                    )
                artifacts.append(artifact)
                verification_items.append({
                    "verified": verification.verified, "checks": list(verification.checks),
                    "sha256": verification.sha256, "size_bytes": verification.size_bytes,
                    # #324: every artifact names its own key (a requirement can produce several images)
                    "artifact_key": artifact.artifact_key, "mime_type": artifact.mime_type,
                })

            for payload in result.payloads:
                artifact, verification = self._persist_payload(
                    build_id=build_id, project_id=project_id, requirement=requirement,
                    provider_name=assignment.provider, payload=payload,
                )
                artifacts.append(artifact)
                verification_items.append(verification)
        except CapabilityExecutionError:
            raise
        except (ArtifactVerificationError, KeyError, OSError, ValueError) as exc:
            raise CapabilityExecutionError(f"artifact verification/storage failed: {exc}") from exc

        event = {
            "event_key": f"{build_id}:{requirement.id}:{assignment.provider}:collect:{assignment.quote.pricing_version}",
            "build_id": build_id, "requirement_id": requirement.id,
            "capability_key": requirement.key, "provider": assignment.provider,
            "provider_operation": "collect", "pricing_version": assignment.quote.pricing_version,
            "status": "SUCCEEDED",
            # migration 048: an unpriced quote has no estimate -- NULL, never its 0 placeholder (pricing_version
            # keeps the 'unpriced:' marker)
            "estimated_cost_usd": (assignment.quote.estimated_cost_usd
                                   if getattr(assignment.quote, "price_known", True) else None),
            "maximum_cost_usd": assignment.quote.maximum_cost_usd,
            "actual_cost_usd": result.actual_cost_usd,
            "usage": dict(result.usage), "evidence": dict(result.evidence),
        }
        artifact_key = artifacts[0].artifact_key if artifacts else None
        verification_evidence = {
            "artifacts": verification_items,
            "provider_evidence": dict(result.evidence),
        }
        # The repository owns the atomic truth transition. In Postgres this
        # commits usage + requirement VERIFIED + attempt SUCCEEDED in one
        # transaction, eliminating the crash window between those writes.
        if not self.repository.finalize_execution_success(
            idempotency_key=idempotency_key, worker_id=self.worker_id,
            build_id=build_id, requirement_id=requirement.id, event=event,
            artifact_key=artifact_key, verification=verification_evidence,
            selected_provider=assignment.provider,
            pricing_version=assignment.quote.pricing_version,
        ):
            raise CapabilityExecutionError("atomic capability finalization failed")
        return tuple(artifacts)

    def execute_plan(
        self,
        *,
        build_id: str,
        project_id: str,
        plan: CapabilityPlan,
        assignments: Mapping[str, CapabilityExecutionAssignment],
        now: float,
    ) -> CapabilityExecutionSummary:
        artifacts: list[CapabilityArtifact] = []
        failed: list[str] = []
        degraded: list[str] = []

        for requirement in _topological_requirements(plan):
            row = self._requirement_row(build_id, requirement.id)
            if row["status"] == "VERIFIED":
                continue
            if row["status"] == "FAILED" and (row.get("verification") or {}).get("degraded") == DEGRADED_RATE_LIMITED:
                failed.append(requirement.id)       # a resumed build: this image was left out already, never asked again
                degraded.append(requirement.id)
                continue
            if not requirement.required and row["status"] in OPTIONAL_LEFT_OUT:
                _LOG.warning("OPTIONAL_CAPABILITY_LEFT_OUT_ON_RESUME build=%s requirement=%s status=%s",
                             build_id, requirement.id, row["status"])
                failed.append(requirement.id)
                continue

            dependency_rows = {
                dep_id: self._requirement_row(build_id, dep_id)
                for dep_id in requirement.dependency_ids
            }
            broken_dependency = next(
                (dep_id for dep_id, dep in dependency_rows.items() if dep["status"] != "VERIFIED"),
                None,
            )
            if broken_dependency is not None:
                current = row["status"]
                self._transition_requirement(
                    build_id=build_id,
                    requirement_id=requirement.id,
                    expected=current,
                    target="BLOCKED",
                )
                failed.append(requirement.id)
                if requirement.required:
                    raise CapabilityExecutionError(
                        f"required dependency {broken_dependency} is not verified for {requirement.id}"
                    )
                continue

            assignment = assignments.get(requirement.id)
            if assignment is None:
                current = row["status"]
                self._transition_requirement(
                    build_id=build_id,
                    requirement_id=requirement.id,
                    expected=current,
                    target="BLOCKED" if requirement.required else "SKIPPED",
                )
                failed.append(requirement.id)
                if requirement.required:
                    raise CapabilityExecutionError(f"no provider assignment for required capability {requirement.key}")
                continue

            selected = row.get("selected_provider")
            if row["status"] in {"QUOTED", "RUNNING"} and selected and selected != assignment.provider:
                # A lost response can leave a paid request in flight. Resume
                # its recorded provider, even if deployment defaults changed.
                raise CapabilityExecutionError(
                    f"provider assignment changed for {requirement.id}; resume with the recorded provider"
                )

            if row["status"] == "PLANNED":
                if not self._transition_requirement(
                    build_id=build_id,
                    requirement_id=requirement.id,
                    expected="PLANNED",
                    target="QUOTED",
                    selected_provider=assignment.provider,
                    pricing_version=assignment.quote.pricing_version,
                ):
                    raise CapabilityExecutionError("requirement quote CAS failed")
                row = self._requirement_row(build_id, requirement.id)
            if row["status"] == "QUOTED":
                if not self._transition_requirement(
                    build_id=build_id,
                    requirement_id=requirement.id,
                    expected="QUOTED",
                    target="RUNNING",
                    selected_provider=assignment.provider,
                    pricing_version=assignment.quote.pricing_version,
                ):
                    raise CapabilityExecutionError("requirement start CAS failed")
                row = self._requirement_row(build_id, requirement.id)
            if row["status"] not in {"RUNNING", "VERIFIED"}:
                raise CapabilityExecutionError(
                    f"requirement {requirement.id} cannot execute from {row['status']}"
                )

            try:
                artifacts.extend(self._execute_one(
                    build_id=build_id,
                    project_id=project_id,
                    requirement=requirement,
                    assignment=assignment,
                    now=now,
                ))
            except CapabilityExecutionError as exc:
                row = self._requirement_row(build_id, requirement.id)
                limited = isinstance(exc, CapabilityRateLimited)
                if row["status"] == "RUNNING" and not (requirement.required and isinstance(exc, CapabilityOutcomeUnknown)):
                    self._transition_requirement(
                        build_id=build_id,
                        requirement_id=requirement.id,
                        expected="RUNNING",
                        target="FAILED",
                        verification=({"degraded": DEGRADED_RATE_LIMITED, "provider": exc.provider,
                                       "retry_after_seconds": exc.retry_after_seconds, "reason": str(exc)} if limited
                                      else {"failure_reason": str(exc)[:500]}),     # the named reason stays in the evidence
                    )
                failed.append(requirement.id)
                if limited:
                    degraded.append(requirement.id)      # unavailable, not broken: the build goes on without the image
                    continue
                if requirement.required:
                    raise

        required_ids = {r.id for r in plan.requirements if r.required}
        rows = {r["requirement_id"]: r for r in self.repository.requirements(build_id=build_id)}
        if any(rows[rid]["status"] != "VERIFIED" for rid in required_ids - set(degraded)):
            status = "FAILED"
        elif failed:
            status = "PARTIAL"
        else:
            status = "VERIFIED"
        return CapabilityExecutionSummary(build_id, status, tuple(artifacts), tuple(failed), tuple(degraded))
