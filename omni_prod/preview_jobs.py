"""RQ entrypoints of the real running previews (M3): start one, stop one. Moved out of worker_tasks.py as it was (E05, step 1 of
docs/design/build-file-split.md).

The queue keeps the names `omni_prod.worker_tasks.execute_preview_launch` and `.stop_preview_task`: jobs wait under them across a
deploy. worker_tasks imports every name below, so both paths reach the same function.
"""
from __future__ import annotations

import logging
import os
import socket
import time


def contract_scope_for_version(*args, **kwargs):
    """worker_tasks' own reader, looked up when it is called: that module imports this one. It goes when the reader moves (step 4)."""
    from .worker_tasks import contract_scope_for_version as read
    return read(*args, **kwargs)


def preview_runtime_host() -> str:
    """Identity of this worker for host-scoped cleanup routing and for the
    external router's upstream address. Set OMNI_PREVIEW_RUNTIME_HOST to a
    name/IP the router can reach when it is not on this host."""
    return os.getenv('OMNI_PREVIEW_RUNTIME_HOST', '').strip() or socket.gethostname()


def preview_probe_host(bind_address: str) -> str:
    explicit = os.getenv('OMNI_PREVIEW_PROBE_HOST', '').strip()
    if explicit:
        return explicit
    return '127.0.0.1' if bind_address in {'0.0.0.0', '', '::'} else bind_address


def _teardown(provider, repo, preview_id: str, started) -> list[str]:
    """Best-effort removal of a container + its source dir. Returns errors
    instead of raising so the caller can still record the real outcome."""
    errors = []
    try:
        provider.stop(started.container_id)
    except Exception as exc:
        errors.append(f'docker rm: {exc}')
    try:
        provider.remove_workdir(started.workdir)
    except Exception as exc:
        errors.append(f'workdir: {exc}')
    if not errors:
        try:
            repo.mark_cleaned(preview_id)
        except Exception as exc:
            errors.append(f'mark_cleaned: {exc}')
    return errors


def _run_preview_launch(preview_id: str, project_id: str, version_id: str, *, repo, provider,
                        runtime_host: str, url_template: str | None, probe_host: str,
                        probe_timeout: float = 30.0, probe_interval: float = 1.0,
                        http_get=None, sleep=time.sleep, clock=time.monotonic,
                        preflight=None, acceptance_runner=None, acceptance_contract=None,
                        acceptance_personas=None) -> str:
    """Returns the final status this task observed/wrote. RUNNING is written
    in exactly one place -- after wait_until_healthy() succeeds -- and only
    if the preview is still STARTING (not stopped by the user meanwhile)."""
    from .preview_runtime import (HealthResult, NotPreviewable, PreviewBackendUnavailable,
                                  external_preview_url, wait_until_healthy)

    # Validate everything that doesn't need a container before starting one.
    try:
        if preflight is not None:
            preflight()
        url = external_preview_url(preview_id, url_template)
    except PreviewBackendUnavailable as exc:
        repo.mark_failed(preview_id, error=f'preview backend not configured: {exc}')
        return 'FAILED'

    try:
        started = provider.start(preview_id=preview_id, project_id=project_id, version_id=version_id)
    except NotPreviewable as exc:
        repo.mark_failed(preview_id, error=str(exc), status='NOT_PREVIEWABLE')
        return 'NOT_PREVIEWABLE'
    except Exception as exc:
        repo.mark_failed(preview_id, error=f'container start failed: {exc}')
        raise

    try:
        if not repo.record_runtime(preview_id, container_id=started.container_id, runtime_host=runtime_host,
                                   host_port=started.host_port, workdir=started.workdir,
                                   data_storage='persistent' if getattr(started, 'data_dir', None) else 'temporary'):
            _teardown(provider, repo, preview_id, started)  # stopped while starting
            return 'STOPPED'

        if started.host_port is None:
            # Crashed before Docker published its port (see
            # DockerPreviewProvider.start). Nothing to probe; report why.
            _, exit_code = provider.is_running(started.container_id)
            health = HealthResult(False, f'container exited before its port was published (exit code {exit_code})', 0)
        else:
            probe_url = f'http://{probe_host}:{started.host_port}{started.contract.health_path}'
            health = wait_until_healthy(
                url=probe_url, is_alive=lambda: provider.is_running(started.container_id),
                timeout_seconds=probe_timeout, interval_seconds=probe_interval,
                http_get=http_get, sleep=sleep, clock=clock,
            )
        if not health.ok:
            try:
                tail = provider.logs(started.container_id, tail=50)
            except Exception as exc:
                tail = f'(logs unavailable: {exc})'
            errors = _teardown(provider, repo, preview_id, started)
            message = f'health probe failed after {health.attempts} attempt(s): {health.detail}'
            if errors:
                message += f'\ncleanup errors: {"; ".join(errors)}'
            message += f'\n--- container logs (tail) ---\n{tail[-2500:]}'
            repo.mark_failed(preview_id, error=message)
            return 'FAILED'

        if not repo.mark_running(preview_id, url=url):
            _teardown(provider, repo, preview_id, started)  # stopped during the probe
            return 'STOPPED'

        # M5 Task 11: process health and release readiness are deliberately
        # separate. A RUNNING preview may remain inspectable even when
        # behavioral acceptance fails; only a PASS report is release-eligible.
        if acceptance_runner is not None:
            from dataclasses import replace
            from .web_saas_acceptance import AcceptanceReport

            def _error_report(summary):
                return AcceptanceReport(
                    status='ERROR', release_eligible=False, summary=summary, checks=(),
                    covered_acceptance_ids=(), missing_acceptance_ids=(),
                    covered_kinds=(), missing_kinds=(), runtime_logs=None,
                )

            # Directive 2026-10-09 §13: when the product's data is persistent,
            # the synthetic acceptance records must not land in it. The probes
            # run against a scratch copy of the same version (no data mount),
            # reached directly on the preview host, which is removed afterwards.
            target, target_url, scratch, report = started, url, None, None
            if getattr(provider, 'persistent_data', False):
                try:
                    sweep = getattr(provider, 'sweep_scratch', None)
                    if callable(sweep):
                        sweep()
                    scratch = provider.start(preview_id=f'{preview_id}-qa', project_id=project_id,
                                             version_id=version_id, persistent=False)
                    if scratch.host_port is None:
                        raise RuntimeError('the acceptance copy exited before its port was published')
                    scratch_health = wait_until_healthy(
                        url=f'http://{probe_host}:{scratch.host_port}{scratch.contract.health_path}',
                        is_alive=lambda: provider.is_running(scratch.container_id),
                        timeout_seconds=probe_timeout, interval_seconds=probe_interval,
                        http_get=http_get, sleep=sleep, clock=clock,
                    )
                    if not scratch_health.ok:
                        raise RuntimeError(f'the acceptance copy did not become healthy: {scratch_health.detail}')
                    target, target_url = scratch, f'http://{probe_host}:{scratch.host_port}'
                except Exception as exc:
                    report = _error_report(f'acceptance copy could not start: {type(exc).__name__}: {exc}'[:500])
            try:
                if report is None:
                    try:
                        report = acceptance_runner.verify(
                            {'id': preview_id, 'project_id': project_id, 'version_id': version_id,
                             'status': 'RUNNING', 'preview_url': target_url},
                            acceptance_contract, acceptance_personas or (),
                        )
                    except Exception as exc:
                        report = _error_report(f'acceptance runner error: {type(exc).__name__}: {exc}')

                    try:
                        alive, exit_code = provider.is_running(target.container_id)
                    except Exception:
                        alive, exit_code = True, None  # do not invent a crash if Docker status is unavailable
                    if not alive:
                        try:
                            tail = provider.logs(target.container_id, tail=100)
                        except Exception as exc:
                            tail = f'(logs unavailable: {exc})'
                        report = replace(
                            report, status='FAIL', release_eligible=False,
                            summary=report.summary + f'; preview crashed during acceptance (exit code {exit_code})',
                        ).with_runtime_logs(tail)
                        try:
                            repo.record_acceptance(preview_id, project_id, version_id, report)
                        finally:
                            crash_message = (f'preview crashed during behavioral acceptance (exit code {exit_code})'
                                             f'\n--- container logs (tail) ---\n{tail[-2500:]}')
                            repo.mark_crashed(preview_id, crash_message)
                            _teardown(provider, repo, preview_id, started)
                        return 'FAILED'

                # Persist after checking liveness so a PASS can never be recorded
                # for a process that died while the behavioral probes were running.
                repo.record_acceptance(preview_id, project_id, version_id, report)
            finally:
                if scratch is not None:
                    for step in (lambda: provider.stop(scratch.container_id),
                                 lambda: provider.remove_workdir(scratch.workdir)):
                        try:
                            step()
                        except Exception:
                            logging.getLogger(__name__).warning('acceptance copy cleanup failed for %s', preview_id,
                                                                exc_info=True)
        return 'RUNNING'
    except Exception as exc:
        errors = _teardown(provider, repo, preview_id, started)
        repo.mark_failed(preview_id, error=f'preview launch aborted: {exc}'
                         + (f'; cleanup errors: {"; ".join(errors)}' if errors else ''))
        raise


def execute_preview_launch(preview_id: str, project_id: str, version_id: str) -> None:
    from .investor_app import _v28, _v28_pool
    from .preview_repository import PostgresPreviewRepository
    from .preview_runtime import (DockerPreviewProvider, NotPreviewable, ensure_durable_workspace,
                                  parse_web_saas_acceptance_plan)
    from .spec_repository import PostgresSpecRepository, SpecNotFound
    from .web_saas_acceptance import WebSaaSAcceptanceRunner

    if _v28_pool is None:
        raise RuntimeError(
            "execute_preview_launch requires OMNI_CREATOR_PERSISTENCE=postgres "
            "in the worker process."
        )
    workspace = _v28.engine.workspace
    provider = DockerPreviewProvider(workspace=workspace)

    acceptance_runner = acceptance_contract = acceptance_personas = None
    try:
        version = workspace.get(project_id=project_id, version_id=version_id)
        plan = parse_web_saas_acceptance_plan(version.repository())
        if plan is not None:
            acceptance_contract = PostgresSpecRepository(_v28_pool).get(version_id, project_id)
            acceptance_personas = plan.personas
            acceptance_runner = WebSaaSAcceptanceRunner(
                required_kinds=plan.required_kinds,
                build_contract=contract_scope_for_version(_v28_pool, project_id=project_id, version_id=version_id))
    except NotPreviewable as exc:
        PostgresPreviewRepository(_v28_pool).mark_failed(
            preview_id, error=f'invalid behavioral acceptance plan: {exc}', status='NOT_PREVIEWABLE'
        )
        return
    except (KeyError, SpecNotFound):
        # Legacy/non-M4B versions can still be previewed, but cannot produce a
        # false M5 acceptance PASS because no runner is configured.
        acceptance_runner = acceptance_contract = acceptance_personas = None

    _run_preview_launch(
        preview_id, project_id, version_id,
        repo=PostgresPreviewRepository(_v28_pool),
        provider=provider,
        runtime_host=preview_runtime_host(),
        url_template=os.getenv('PREVIEW_DOMAIN_TEMPLATE'),
        probe_host=preview_probe_host(provider.bind_address),
        probe_timeout=float(os.getenv('OMNI_PREVIEW_HEALTH_TIMEOUT_SECONDS', '30')),
        preflight=lambda: ensure_durable_workspace(workspace),
        acceptance_runner=acceptance_runner, acceptance_contract=acceptance_contract,
        acceptance_personas=acceptance_personas,
    )


def _run_preview_stop(preview_id: str, *, repo, provider, this_host: str) -> dict:
    info = repo.get_runtime(preview_id)
    if info is None:
        return {'cleaned': False, 'reason': 'unknown preview'}
    if info['status'] not in ('STOPPED', 'EXPIRED'):
        # Never tear down a STARTING/RUNNING preview from a (stale or
        # duplicate) cleanup job -- only the API's stop transition licenses it.
        return {'cleaned': False, 'reason': f'status is {info["status"]}'}
    if info.get('cleaned_at'):
        return {'cleaned': True, 'reason': 'already cleaned'}
    if info.get('runtime_host') and info['runtime_host'] != this_host:
        # Wrong Docker daemon / wrong filesystem. Surfacing this as a job
        # failure beats "cleaning" nothing and marking it clean.
        raise RuntimeError(f'preview {preview_id} runs on {info["runtime_host"]}, this worker is {this_host}; '
                           'the stop task must be consumed from that host\'s queue')
    if info.get('container_id'):
        provider.stop(info['container_id'])  # idempotent; raises on real docker failure
    if info.get('workdir'):
        provider.remove_workdir(info['workdir'])
    repo.mark_cleaned(preview_id)
    return {'cleaned': True, 'reason': 'container and workdir removed'}


def stop_preview_task(preview_id: str) -> None:
    from .investor_app import _v28, _v28_pool
    from .preview_repository import PostgresPreviewRepository
    from .preview_runtime import DockerPreviewProvider

    if _v28_pool is None:
        raise RuntimeError("stop_preview_task requires OMNI_CREATOR_PERSISTENCE=postgres in the worker process.")
    _run_preview_stop(
        preview_id,
        repo=PostgresPreviewRepository(_v28_pool),
        provider=DockerPreviewProvider(workspace=_v28.engine.workspace),
        this_host=preview_runtime_host(),
    )
