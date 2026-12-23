"""Skills OS: every skill of the autonomous completion directive §9 (427 keys
in 33 categories, `skills_taxonomy.json`), as a full SkillContract.

Implementation, evidence and gaps are declared per skill in IMPL below and
only there. A skill that has no entry has no code on a real path: it is
NOT_IMPLEMENTED, explicitly -- never a name with a status attached.
Category templates fill the descriptive fields (who runs it, who verifies
it, data and commercial policy); they do not make a skill exist.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..runtime_bindings import Evidence
from .contracts import SkillContract
from .evidence import BACKUP, DEPLOY, ECONOMICS, FREE, PAID, REHEARSAL_ACCEPT, VERIFY_REPLAY

TAXONOMY: dict[str, list[str]] = json.loads((Path(__file__).with_name('skills_taxonomy.json')).read_text(encoding='utf-8'))

U = lambda path, note='': Evidence('unit', path, note)  # noqa: E731
# Real Chromium against fixture products (tests/test_visual_qa.py RealBrowserTests).
VQ = Evidence('integration', 'tests/test_visual_qa.py', 'real browser on fixture products')

# category -> (primary agent, verifier agent, targets, cost model, data policy, providers)
_CAT = {
    'Discovery / Requirements': ('discovery_agent', 'behavioral_acceptance_agent', ('web',), 'deterministic ($0)', 'user request + answers; no secrets', ()),
    'Planning': ('product_planner', 'executive_orchestrator', ('web',), 'deterministic ($0)', 'contract data only', ()),
    'Architecture': ('architecture_agent', 'code_review_agent', ('web',), 'one model call within the build budget', 'contract data only', ('gemini',)),
    'UX/UI': ('ux_ui_design_agent', 'qa_agent', ('web',), 'instructions inside generation calls', 'no user data', ('gemini',)),
    'Frontend': ('frontend_agent', 'browser_rehearsal_agent', ('web',), 'part of code-generation calls', 'synthetic data in tests', ('gemini',)),
    'Backend': ('backend_agent', 'behavioral_acceptance_agent', ('web',), 'part of code-generation calls', 'synthetic data in tests', ('gemini',)),
    'Database': ('database_agent', 'qa_agent', ('web',), 'part of code generation; platform DB ops $0', 'tenant-isolated; backups encrypted at rest by the store', ()),
    'Authentication': ('identity_auth_agent', 'security_agent', ('web',), '$0 (platform identity)', 'password hashes, session hashes only', ()),
    'Integration': ('integration_agent', 'security_agent', ('web',), 'provider dependent', 'secret references only', ()),
    'Coding': ('coding_agent', 'code_review_agent', ('web',), 'model calls within the build budget', 'generated repository only', ('gemini',)),
    'QA': ('qa_agent', 'quality_gate_agent', ('web',), 'sandbox time ($0 marginal)', 'synthetic data, scratch storage', ()),
    'Browser': ('browser_rehearsal_agent', 'quality_gate_agent', ('web',), 'sandbox time ($0 marginal)', 'synthetic data', ()),
    'Repair': ('repair_agent', 'qa_agent', ('web',), 'model calls within the build budget', 'generated repository only', ('gemini',)),
    'Security': ('security_agent', 'quality_gate_agent', ('web',), '$0', 'findings only, never secret values', ()),
    'Compliance': ('compliance_ip_agent', 'quality_gate_agent', ('web',), '$0', 'rights evidence only', ()),
    'Provider Routing': ('provider_router_agent', 'compliance_ip_agent', ('web',), 'selection is $0; calls are metered', 'prompts sent to approved providers only', ('gemini', 'openai', 'anthropic')),
    'Economics': ('cost_economics_agent', 'quality_gate_agent', ('web',), '$0', 'amounts per build, no card data', ()),
    'Infrastructure': ('infrastructure_agent', 'sre_reliability_agent', ('web',), 'host time', 'no customer content', ()),
    'Deployment': ('deployment_agent', 'release_agent', ('web',), 'host time', 'preview data per project', ()),
    'Release': ('release_agent', 'quality_gate_agent', ('web',), '$0', 'versions + artifacts', ()),
    'Observability': ('observability_agent', 'sre_reliability_agent', ('web',), '$0', 'events in customer language, no prompts/secrets', ()),
    'Backup / Recovery': ('backup_recovery_agent', 'quality_gate_agent', ('web',), 'storage bytes', 'backups in the platform object store', ()),
    'Performance': ('performance_agent', 'quality_gate_agent', ('web',), 'sandbox time', 'synthetic data', ()),
    'Accessibility': ('accessibility_agent', 'qa_agent', ('web',), 'instructions + checks', 'no user data', ()),
    'Localization': ('localization_rtl_agent', 'qa_agent', ('web',), 'instructions + checks', 'no user data', ()),
    'SEO': ('seo_web_quality_agent', 'qa_agent', ('web',), 'instructions', 'no user data', ()),
    'Analytics': ('analytics_agent', 'compliance_ip_agent', ('web',), 'n/a', 'consent required', ()),
    'Media — Image': ('image_agent', 'compliance_ip_agent', ('web', 'media'), 'per image (provider price)', 'prompts + outputs, rights recorded', ('replicate',)),
    'Media — Video': ('video_agent', 'compliance_ip_agent', ('media',), 'per second (provider price)', 'rights recorded', ()),
    'Voice': ('voice_speech_agent', 'compliance_ip_agent', ('media',), 'per character/second', 'voice consent required', ()),
    'Audio / Music': ('audio_music_agent', 'compliance_ip_agent', ('media',), 'per track', 'license recorded', ()),
    'Automation': ('automation_agent', 'qa_agent', ('automation',), 'per run', 'secret references only', ()),
    '2D Games': ('game_engineering_2d_agent', 'game_qa_2d_agent', ('game2d',), 'model calls + browser time', 'no user data', ('gemini',)),
}

# skill_key -> (implementation, evidence, gap)
IMPL: dict[str, tuple[tuple[str, ...], tuple, str]] = {
    # Discovery / Requirements
    'intent_classification': (('omni_prod.product_architect:ProductArchitect',), (PAID,), 'keyword families, no model'),
    'requirement_extraction': (('omni_prod.discovery:requirements_text', 'omni_prod.product_architect:ProductArchitect'), (PAID, REHEARSAL_ACCEPT), ''),
    'ambiguity_detection': (('omni_prod.discovery:next_group',), (PAID,), 'fixed question set'),
    'smart_question_generation': (('omni_prod.discovery:next_group',), (PAID,), 'deterministic questions, not generated'),
    'safe_default_selection': (('omni_prod.discovery:answer',), (PAID,), ''),
    'acceptance_criteria_generation': (('omni_prod.autonomous_agents:ArchitectAgent',), (REHEARSAL_ACCEPT,), ''),
    'acceptance_contract_generation': (('omni_prod.web_saas_acceptance:acceptance_scope',), (REHEARSAL_ACCEPT, U('tests/test_demand_driven_infrastructure.py')), ''),
    'functional_requirement_generation': (('omni_prod.product_architect:ProductArchitect',), (PAID,), ''),
    'scope_detection': (('omni_prod.discovery:detection_text', 'omni_prod.product_architect:ProductArchitect'), (U('tests/test_brief_capability_detection.py'),), ''),
    'constraint_extraction': (('omni_prod.product_architect:no_login_requested',), (PAID,), ''),
    'dependency_analysis': (('omni_prod.capability_planner:CapabilityPlanner',), (PAID,), ''),
    # Planning
    'build_plan_generation': (('omni_prod.creator_plan:build_plan_preview',), (PAID,), ''),
    'cost_estimation': (('omni_prod.build_cost_plan:build_economics_quote',), (PAID,), ''),
    'capability_closure': (('omni_prod.agent_os.resolver:resolve',), (U('tests/test_agent_os.py'),), 'web/SaaS families only'),
    'task_decomposition': (('omni_prod.agent_os.runtime:AgentRuntime',), (U('tests/test_agent_os.py'),), ''),
    'task_dependency_generation': (('omni_prod.agent_os.runtime:AgentRuntime',), (U('tests/test_agent_os.py'),), ''),
    'agent_assignment': (('omni_prod.agent_os.recorder:BuildAgentRecorder',), (U('tests/test_agent_os.py'),), ''),
    # Architecture
    'stack_selection': (('omni_prod.product_architect:ProductArchitect',), (PAID,), 'one self-contained web stack'),
    'data_model_design': (('omni_prod.autonomous_agents:ArchitectAgent',), (REHEARSAL_ACCEPT,), ''),
    'api_contract_design': (('omni_prod.autonomous_agents:ArchitectAgent',), (REHEARSAL_ACCEPT,), ''),
    'multi_tenant_architecture': (('omni_prod.preview_runtime:project_data_dir',), (FREE,), 'platform-level isolation of generated data'),
    # UX/UI
    'design_system_generation': (('omni_prod.skills_runtime:VISUAL_DESIGN',), (PAID,), 'instruction + CSS heuristic'),
    'design_token_generation': (('omni_prod.skills_runtime:VISUAL_DESIGN',), (PAID,), ''),
    'form_design': (('omni_prod.skills_runtime:FORM_VALIDATION',), (PAID,), ''),
    'empty_state_design': (('omni_prod.skills_runtime:UI_STATES',), (PAID,), ''),
    'error_state_design': (('omni_prod.skills_runtime:UI_STATES',), (PAID,), ''),
    'loading_state_design': (('omni_prod.skills_runtime:UI_STATES',), (PAID,), ''),
    'responsive_layout': (('omni_prod.skills_runtime:VISUAL_DESIGN',), (PAID,), ''),
    'rtl_design': (('omni_prod.skills_runtime:TEXT_LOCALE',), (PAID,), ''),
    # Frontend
    'page_generation': (('omni_prod.autonomous_agents:GeneratorAgent',), (REHEARSAL_ACCEPT,), ''),
    'form_generation': (('omni_prod.autonomous_agents:GeneratorAgent',), (REHEARSAL_ACCEPT,), ''),
    'client_validation': (('omni_prod.skills_runtime:FORM_VALIDATION',), (PAID,), ''),
    'api_binding': (('omni_prod.autonomous_agents:GeneratorAgent',), (REHEARSAL_ACCEPT,), ''),
    'rtl_implementation': (('omni_prod.skills_runtime:TEXT_LOCALE',), (PAID,), ''),
    'table_generation': (('omni_prod.autonomous_agents:GeneratorAgent',), (REHEARSAL_ACCEPT,), ''),
    # Backend
    'api_endpoint_generation': (('omni_prod.autonomous_agents:GeneratorAgent',), (REHEARSAL_ACCEPT,), ''),
    'request_validation': (('omni_prod.skills_runtime:FORM_VALIDATION',), (REHEARSAL_ACCEPT,), ''),
    'business_logic_generation': (('omni_prod.autonomous_agents:GeneratorAgent',), (REHEARSAL_ACCEPT,), ''),
    'server_error_handling': (('omni_prod.autonomous_agents:GeneratorAgent',), (REHEARSAL_ACCEPT,), ''),
    # Database
    'schema_generation': (('omni_prod.autonomous_agents:GeneratorAgent',), (REHEARSAL_ACCEPT,), 'SQLite in DATA_DIR'),
    'migration_validation': (('omni_prod.migrate:main', 'path:infra/staging/verify_neon_bootstrap.py'), (DEPLOY,), 'platform migrations only'),
    'data_integrity_validation': (('omni_prod.skills_runtime:DATA_INTEGRITY',), (PAID,), ''),
    'persistence_verification': (('omni_prod.preview_durability:selftest',), (DEPLOY, FREE), 'previews only'),
    'data_isolation': (('omni_prod.preview_runtime:project_data_dir',), (FREE, DEPLOY), ''),
    'scratch_database_generation': (('omni_prod.behavior_acceptance:BehaviorAcceptanceExecutor', 'omni_prod.preview_runtime:DockerPreviewProvider'), (REHEARSAL_ACCEPT, DEPLOY), ''),
    'backup_generation': (('omni_prod.backup:snapshot',), (BACKUP,), ''),
    'restore_validation': (('omni_prod.backup:verify',), (BACKUP,), ''),
    # Authentication skills are for GENERATED products (identity_auth_agent). 148AI's own
    # accounts are a platform capability (TRUTH_MATRIX 'platform_accounts'), not evidence here.
    'signup': ((), (), 'generated-app sign-up not implemented; platform accounts are tracked separately'),
    'login': ((), (), 'generated-app login not implemented; platform accounts are tracked separately'),
    'logout': ((), (), 'generated-app logout not implemented; platform accounts are tracked separately'),
    'session_management': ((), (), 'generated-app session management not implemented; platform accounts are tracked separately'),
    'email_verification': ((), (), 'generated-app email verification not implemented; platform accounts are tracked separately'),
    'password_reset': ((), (), 'generated-app password reset not implemented; platform accounts are tracked separately'),
    'account_deletion': ((), (), 'generated-app account deletion not implemented; platform accounts are tracked separately'),
    'account_export': ((), (), 'generated-app account export not implemented; platform accounts are tracked separately'),
    # Integration -- for GENERATED products (integration_agent). The platform's own model-provider
    # health/429/fallback handling is routing (provider_router_agent), not generated-app integration.
    'integration_health_check': ((), (), 'generated-app integrations not implemented; model-provider probe is platform routing'),
    'rate_limit_handling': ((), (), 'generated-app integrations not implemented; model 429 handling is platform routing'),
    'provider_fallback': ((), (), 'generated-app integrations not implemented; model fallback is platform routing'),
    'external_error_normalization': ((), (), 'generated-app integrations not implemented'),
    # Coding
    'file_create': (('omni_prod.autonomous_agents:GeneratorAgent',), (REHEARSAL_ACCEPT,), ''),
    'file_modify': (('omni_prod.autonomous_agents:RepairAgent',), (REHEARSAL_ACCEPT,), ''),
    'repository_patch_application': (('omni_prod.repository_patch:normalize_repo_path',), (REHEARSAL_ACCEPT,), ''),
    'dependency_add': (('omni_prod.dependency_policy:DependencyGateExecutor',), (REHEARSAL_ACCEPT,), 'pinned allowlist only'),
    # QA
    'unit_test_generation': (('omni_prod.autonomous_agents:GeneratorAgent',), (REHEARSAL_ACCEPT,), ''),
    'unit_test_execution': (('omni_prod.remote_sandbox:RemoteSandboxRepositoryExecutor',), (VERIFY_REPLAY, REHEARSAL_ACCEPT, DEPLOY, U('tests/test_acceptance_coverage.py'), U('tests/test_release_policy.py')), ''),
    'api_test': (('omni_prod.behavior_acceptance:BehaviorAcceptanceExecutor',), (VERIFY_REPLAY, REHEARSAL_ACCEPT), ''),
    'behavioral_acceptance_test': (('omni_prod.behavior_acceptance:BehaviorAcceptanceExecutor', 'omni_prod.web_saas_acceptance:WebSaaSAcceptanceRunner'), (VERIFY_REPLAY, REHEARSAL_ACCEPT), ''),
    'requirement_traceability_test': (('omni_prod.web_saas_acceptance:WebSaaSAcceptanceRunner',), (VERIFY_REPLAY, REHEARSAL_ACCEPT), 'acceptance IDs -> steps'),
    'persistence_test': (('omni_prod.preview_durability:selftest',), (DEPLOY, FREE), ''),
    'restart_test': (('omni_prod.preview_durability:selftest',), (DEPLOY, FREE), ''),
    'resume_test': (('omni_prod.maintenance:recover_lost_running', 'omni_prod.build_checkpoint:load'), (U('tests/test_crash_resume_pg.py'),), 'S4.2: a worker killed at four points on real PostgreSQL; no real-server crash-verify run yet'),
    'cancellation_test': (('omni_prod.postdeploy_checks:stage_cancel_verify',), (FREE,), ''),
    'cost_test': (('omni_prod.worker_tasks:metered_llm_cost',), (U('tests/test_actual_cost_settlement.py'),), ''),
    'regression_test': (('omni_prod.agent_os.meta:regression_guardian',), (U('tests/test_agent_os.py'),), ''),
    'migration_test': (('path:infra/staging/verify_neon_bootstrap.py',), (DEPLOY,), ''),
    'provider_failure_test': (('omni_prod.agent_os.meta:failure_injection',), (U('tests/test_failure_injection.py'),), 'simulated providers'),
    'negative_test': (('omni_prod.web_saas_acceptance:WebSaaSAcceptanceRunner',), (VERIFY_REPLAY, REHEARSAL_ACCEPT), ''),
    # Browser
    'browser_launch': (('omni_prod.browser_probe:BrowserFlowExecutor',), (PAID, DEPLOY), ''),
    'page_load_test': (('omni_prod.preview_smoke:PreviewReadyExecutor',), (VERIFY_REPLAY, PAID, U('tests/test_preview_smoke.py')), ''),
    'form_test': (('omni_prod.browser_probe:BrowserFlowExecutor',), (PAID, DEPLOY), 'fills forms by field type'),
    'click_test': (('omni_prod.browser_probe:BrowserFlowExecutor',), (PAID,), ''),
    'javascript_error_detection': (('omni_prod.browser_probe:BrowserFlowExecutor',), (VERIFY_REPLAY, DEPLOY), ''),
    'network_error_detection': (('omni_prod.browser_probe:BrowserFlowExecutor',), (DEPLOY,), '5xx answers'),
    'browser_acceptance_test': (('omni_prod.browser_probe:BrowserFlowExecutor',), (VERIFY_REPLAY, PAID, REHEARSAL_ACCEPT), ''),
    # Repair
    'failure_classification': (('omni_prod.attempt_ledger:classify_execution',), (REHEARSAL_ACCEPT,), ''),
    'minimal_patch_generation': (('omni_prod.autonomous_agents:RepairAgent',), (REHEARSAL_ACCEPT, U('tests/test_repair_sees_main_file.py')), ''),
    'repair_execution': (('omni_prod.autonomous_agents:RepairAgent',), (REHEARSAL_ACCEPT, U('tests/test_repair_stop_loss.py')), ''),
    'repair_verification': (('omni_prod.remote_sandbox:RemoteSandboxRepositoryExecutor', 'omni_prod.behavior_acceptance:BehaviorAcceptanceExecutor'), (REHEARSAL_ACCEPT,), ''),
    'retry_decision': (('omni_prod.autonomous_core:AutonomousProductEngine',), (REHEARSAL_ACCEPT, U('tests/test_repair_stop_loss.py')), 'bounded rounds'),
    # Security
    'secret_detection': (('omni_prod.security_testing:hostile_repository_scan',), (VERIFY_REPLAY, PAID, U('tests/test_m49_clean_room.py')), 'static'),
    'xss_check': (('omni_prod.skills_runtime:TEXT_LOCALE', 'omni_prod.product_review:ProductReviewExecutor'), (REHEARSAL_ACCEPT,), 'review + instruction, no dynamic XSS probe'),
    'preview_access_check': (('omni_prod.preview_access:PreviewAccess',), (FREE,), ''),
    'security_release_gate': (('omni_prod.worker_tasks:evaluate_release_gates',), (PAID, U('tests/test_release_policy.py')), ''),
    'csrf_check': (('omni_prod.browser_session:extract_session_token',), (U('tests/test_v24_auth.py'),), 'platform API only'),
    # Compliance
    'commercial_provider_validation': (('omni_prod.agent_os.providers:commercial_status',), (U('tests/test_agent_os.py'),), ''),
    'copyright_risk_detection': (('omni_prod.rights_ip:RightsEngine',), (PAID,), ''),
    'ip_warning_generation': (('omni_prod.rights_ip:RightsEngine',), (PAID,), ''),
    'commercial_use_policy_check': (('omni_prod.agent_os.providers:commercial_status',), (U('tests/test_agent_os.py'),), ''),
    # Provider routing
    'capability_provider_match': (('omni_prod.routed_gateway:RoutedModelGateway',), (PAID,), ''),
    'provider_health_check': (('omni_prod.model_probe:probe',), (Evidence('live', 'model-probe run 42527017456', '', 'f299889', 'worker-host', ('model provider availability',)),), ''),
    'provider_cost_compare': (('omni_prod.routed_gateway:RoutedModelGateway',), (PAID,), ''),
    'provider_quality_compare': (('omni_prod.routed_gateway:RoutedModelGateway',), (PAID,), 'catalog quality scores'),
    'provider_selection': (('omni_prod.routed_gateway:RoutedModelGateway',), (PAID, REHEARSAL_ACCEPT), ''),
    'provider_fallback_selection': (('omni_prod.routed_gateway:RoutedModelGateway',), (U('tests/test_provider_quota_and_dialects.py'),), ''),
    'provider_retry': (('omni_prod.routed_gateway:RoutedModelGateway',), (U('tests/test_provider_quota_and_dialects.py'),), ''),
    'model_selection': (('omni_prod.routed_gateway:RoutedModelGateway',), (PAID,), ''),
    'commercial_permission_check': (('omni_prod.agent_os.providers:commercial_status',), (U('tests/test_agent_os.py'),), ''),
    # Economics
    'build_quote': (('omni_prod.build_cost_plan:build_economics_quote',), (PAID,), ''),
    'credit_reservation': (('omni_prod.subscription_store:PostgresSubscriptionService',), (PAID, FREE), ''),
    'usage_metering': (('omni_prod.attempt_ledger:metered_cost',), (), ''),
    'provider_price_lookup': (('omni_prod.model_catalog:load_model_catalog',), (), 'versioned catalog'),
    'actual_cost_calculation': (('omni_prod.worker_tasks:metered_llm_cost',), (U('tests/test_actual_cost_settlement.py'),), ''),
    'credit_settlement': (('omni_prod.worker_tasks:resolve_m5_billing',), (U('tests/test_actual_cost_settlement.py'),), ''),
    'unused_reservation_release': (('omni_prod.subscription_store:PostgresSubscriptionService',), (FREE,), ''),
    'budget_guard': (('omni_prod.model_policy:authorize_model_call',), (PAID,), 'ceiling bound to the reservation'),
    'reconciliation': (('omni_prod.qa_budget:qa_used_usd',), (U('tests/test_golden_mod_path_live_postgres.py'),), 'QA ledger'),
    'margin_calculation': (('omni_prod.economics_report:compute',), (ECONOMICS, U('tests/test_economics_report.py')),
                           'margin UNKNOWN until revenue exists; costs from the ledger'),
    'agent_budget_assignment': (('omni_prod.agent_os.runtime:AgentRuntime',), (U('tests/test_agent_os.py'),), ''),
    # Infrastructure
    'worker_health_check': (('omni_prod.postdeploy_checks:stage_free',), (FREE, DEPLOY), ''),
    'queue_health_check': (('path:.github/workflows/deploy-worker.yml',), (DEPLOY,), ''),
    'storage_health_check': (('path:.github/workflows/deploy-worker.yml',), (DEPLOY,), ''),
    'database_health_check': (('omni_prod.postdeploy_checks:stage_free',), (FREE,), ''),
    'queue_job_submit': (('omni_prod.queueing:enqueue_build',), (PAID, FREE), ''),
    'job_resume': (('omni_prod.maintenance:recover_lost_running', 'omni_prod.build_checkpoint:CheckpointWriter'), (U('tests/test_crash_resume_pg.py'),), 'S4.2: a lost build with a usable checkpoint is requeued once and continues from it; without one, a paid call ends it FAILED provider_liability_unknown as before; no real-server crash-verify run yet'),
    'job_cancel': (('omni_prod.build_control:BuildControl', 'omni_prod.job_repository:PostgresBuildRepository.request_cancel'), (FREE,), ''),
    'job_timeout': (('omni_prod.sandbox:run_sandbox',), (U('tests/test_sandbox_cleanup.py'),), ''),
    'stale_job_recovery': (('omni_prod.maintenance:recover_lost_running', 'omni_prod.maintenance:redispatch_lost'), (), ''),
    'environment_validation': (('path:infra/worker-host/write-env.sh',), (DEPLOY,), ''),
    # Deployment (previews)
    'preview_prepare': (('omni_prod.preview_runtime:DockerPreviewProvider',), (FREE,), ''),
    'preview_deploy': (('omni_prod.preview_runtime:DockerPreviewProvider',), (FREE, PAID), ''),
    'preview_health_check': (('omni_prod.preview_runtime:wait_until_healthy',), (FREE,), ''),
    'preview_access_protect': (('omni_prod.preview_access:PreviewAccess', 'omni_prod.preview_router:make_handler'), (FREE,), ''),
    'preview_token_issue': (('omni_prod.preview_access:PreviewAccess.issue',), (FREE,), ''),
    'preview_token_revoke': (('omni_prod.preview_access:PreviewAccess.set_mode',), (FREE,), ''),
    'deployment_verification': (('omni_prod.postdeploy_checks:main',), (FREE,), 'platform deploy'),
    'deployment_rollback': (('path:STATUS.md',), (), 'documented procedure, not automated'),
    # Release
    'version_create': (('omni_prod.workspace:PostgresProjectWorkspace.commit',), (PAID, FREE), ''),
    'artifact_commit': (('omni_prod.workspace:PostgresProjectWorkspace.commit',), (PAID,), ''),
    'release_evidence_generation': (('omni_prod.worker_tasks:_run_live_build_job',), (PAID,), ''),
    'release_gate': (('omni_prod.worker_tasks:evaluate_release_gates',), (PAID,), ''),
    'rollback_point_create': (('omni_prod.workspace:PostgresProjectWorkspace.restore',), (U('tests/test_golden_mod_path_live_postgres.py'),), ''),
    # Observability
    'execution_trace': (('omni_prod.build_control:BuildControl',), (FREE, PAID), ''),
    'agent_trace': (('omni_prod.agent_os.recorder:BuildAgentRecorder',), (U('tests/test_agent_os.py'),), ''),
    'provider_trace': (('omni_prod.attempt_ledger:persist_attempts',), (PAID,), ''),
    'cost_trace': (('omni_prod.attempt_ledger:AttemptRecorder',), (PAID,), ''),
    'failure_trace': (('omni_prod.behavior_acceptance:BehaviorAcceptanceExecutor',), (REHEARSAL_ACCEPT,), ''),
    'structured_logging': (('omni_prod.build_control:BuildControl',), (FREE,), ''),
    # Backup / Recovery
    'database_backup': (('omni_prod.backup:upload', 'path:.github/workflows/backup-restore.yml'), (BACKUP,), 'same object store as artifacts'),
    'artifact_backup': (('omni_prod.backup:snapshot',), (BACKUP,), 'content-addressed artifacts re-verified'),
    'project_backup': (('omni_prod.backup:snapshot',), (BACKUP,), ''),
    'backup_validation': (('omni_prod.backup:verify',), (BACKUP,), ''),
    'restore_database': (('path:.github/workflows/backup-restore.yml',), (BACKUP,), 'into a throw-away database'),
    'restore_project': (('omni_prod.backup:verify',), (BACKUP,), ''),
    'restore_artifact': (('omni_prod.backup:fetch',), (BACKUP,), ''),
    'restore_verification': (('omni_prod.backup:verify',), (BACKUP,), ''),
    'disaster_recovery_test': (('path:.github/workflows/backup-restore.yml',), (BACKUP,), 'restore drill only; no failover'),
    # Accessibility / Localization (instructions + review)
    # Measured by visual_qa in a real browser (shadow mode: recorded, not yet blocking).
    'label_test': (('omni_prod.visual_qa:VisualQAExecutor', 'omni_prod.consistency_gate:scan'), (VERIFY_REPLAY, VQ), 'unlabelled_field rule, advisory'),
    'contrast_test': (('omni_prod.visual_qa:VisualQAExecutor',), (VERIFY_REPLAY, VQ), 'WCAG AA ratio, advisory'),
    'touch_target_test': (('omni_prod.visual_qa:VisualQAExecutor',), (VERIFY_REPLAY, VQ), 'mobile 24x24 CSS px, advisory'),
    'mobile_view_test': (('omni_prod.visual_qa:VisualQAExecutor',), (VERIFY_REPLAY, VQ), '390x844; layout rules enforced'),
    'desktop_view_test': (('omni_prod.visual_qa:VisualQAExecutor',), (VERIFY_REPLAY, VQ), '1440x900; layout rules enforced'),
    'responsive_test': (('omni_prod.visual_qa:VisualQAExecutor',), (VERIFY_REPLAY, VQ), 'overflow/offscreen/viewport; enforced'),
    'hebrew_localization': (('omni_prod.skills_runtime:TEXT_LOCALE',), (PAID,), ''),
    'rtl_layout': (('omni_prod.skills_runtime:TEXT_LOCALE',), (PAID,), ''),
    'locale_date': (('omni_prod.skills_runtime:TEXT_LOCALE',), (PAID,), ''),
    # Media — Image (provider configured on the API; no verified artifact yet)
    'text_to_image': (('omni_prod.providers.image_provider:PredictionImageProvider',), (U('tests/test_replicate_image_test.py'),), 'no verified real generation'),
    'image_quality_check': (('omni_prod.providers.image_provider:sniff_image',), (U('tests/test_replicate_image_test.py'),), 'format/size only'),
}

# Named blockers (external, not engineering).
BLOCKED_SKILLS = {
    'google_oauth': 'OAuth client registration (founder account) not provided',
    'apple_oauth': 'Apple developer account not provided',
    'text_to_video': 'no commercial video provider contracted',
    'image_to_video': 'no commercial video provider contracted',
    'video_to_video': 'no commercial video provider contracted',
    'lip_sync': 'no commercial video provider contracted',
    'voice_clone_where_licensed': 'no licensed voice provider contracted',
    'music_generation': 'no commercially licensed music provider contracted',
}
CONFIG_SKILLS = {  # implemented code that needs configuration not observed on the build worker
    'text_to_image': ('OMNI_IMAGE_PROVIDER_BASE_URL', 'OMNI_IMAGE_PROVIDER_API_KEY_REF', 'OMNI_IMAGE_PROVIDER_MODEL'),
}


# V10 step 3 (docs/design/agents-skills-single-source.md): the runtime prompt skills (skills_runtime.WEB_SKILLS and
# CREW_SKILLS) and the gate units (omni_prod/skill_units/*) that no Agent OS skill named. Each is linked here, to the
# Agent OS skill that does the same work, ONLY where the link leaves that skill's status_of result unchanged (the test
# recomputes every status without these links). Every other one is in UNLINKED with the reason. Linking one of those
# moves a status the planner reads, which is step 9 of the design: the owner's decision, not made here.
LINKS: dict[str, tuple[str, ...]] = {
    'requirement_extraction': ('omni_prod.skills_runtime:REQUEST_FIDELITY',),
    'acceptance_criteria_generation': ('omni_prod.skills_runtime:ACCEPTANCE_PLAN',),
    'unit_test_generation': ('omni_prod.skills_runtime:TEST_DESIGN',),
    'minimal_patch_generation': ('omni_prod.skills_runtime:REPAIR_METHOD',),
    'xss_check': ('omni_prod.skills_runtime:SECURITY_BASICS',),
    'functional_requirement_generation': ('omni_prod.skills_runtime:SPEC_PRECISION',),
    'api_contract_design': ('omni_prod.skills_runtime:API_DESIGN',),
    'data_model_design': ('omni_prod.skills_runtime:DATA_MODEL',),
    'server_error_handling': ('omni_prod.skills_runtime:ERROR_RESILIENCE',),
    'label_test': ('omni_prod.skills_runtime:ACCESSIBILITY', 'omni_prod.skill_units.a11y_alt_text.probe:probe', 'omni_prod.skill_units.a11y_labels.probe:probe'),
    'contrast_test': ('omni_prod.skill_units.a11y_contrast.probe:probe',),
    'design_system_generation': ('omni_prod.skills_runtime:VISUAL_HIERARCHY', 'omni_prod.skills_runtime:VISUAL_CONSISTENCY'),
    'rtl_design': ('omni_prod.skills_runtime:HEBREW_TYPOGRAPHY',),
    'design_token_generation': ('omni_prod.skills_runtime:COLOR_THEORY',),
    'copyright_risk_detection': ('omni_prod.skill_units.rights_font_source.probe:probe', 'omni_prod.skill_units.rights_image_source.probe:probe', 'omni_prod.skill_units.rights_media_source.probe:probe'),
}
_MOVES = 'the nearest Agent OS skill, {}, has no code: the link would move it NOT_IMPLEMENTED -> IMPLEMENTED (step 9)'
_STALE = ('the nearest Agent OS skill, secret_detection, is REAL_SERVER_VERIFIED: one more implementation file makes its '
          'live evidence stale and it would drop to UNIT_TESTED')
_CAP = ('the nearest Agent OS skill, {}, is model instruction only: a platform check lifts that cap and, once its '
        'live evidence is fresh, it would rise to REAL_SERVER_VERIFIED (the review of 851115e4)')
UNLINKED: dict[str, str] = {
    'omni_prod.skill_units.design_minimum.probe:probe': _CAP.format('design_system_generation'),
    'omni_prod.skill_units.blocks_empty.probe:probe': _CAP.format('empty_state_design'),
    'omni_prod.skills_runtime:PERFORMANCE_BASICS': _MOVES.format('frontend_performance_test'),
    'omni_prod.skills_runtime:COPY_QUALITY': _MOVES.format('translation_validation'),
    'omni_prod.skills_runtime:LANDING_CONVERSION': _MOVES.format('conversion_metric'),
    'omni_prod.skills_runtime:GAME_2D': _MOVES.format('game_loop_design'),
    'omni_prod.skills_runtime:CODE_STRUCTURE': _MOVES.format('code_cleanup'),
    'omni_prod.skills_runtime:SITE_AUTH': _MOVES.format('auth_ui'),
    'omni_prod.skills_runtime:MICRO_INTERACTIONS': _MOVES.format('loading_ui'),
    'omni_prod.skill_units.a11y_focus.probe:probe': _MOVES.format('focus_order_test'),
    'omni_prod.skill_units.a11y_heading_order.probe:probe': _MOVES.format('semantic_html_test'),
    'omni_prod.skill_units.brand_name.probe:probe': _MOVES.format('brand_consistency'),
    'omni_prod.skill_units.copy_filler.probe:probe': _MOVES.format('translation_validation'),
    'omni_prod.skill_units.copy_placeholder.probe:probe': _MOVES.format('missing_translation_detection'),
    'omni_prod.skill_units.he_gender.probe:probe': _MOVES.format('translation_validation'),
    'omni_prod.skill_units.he_grammar.probe:probe': _MOVES.format('translation_validation'),
    'omni_prod.skill_units.he_translationese.probe:probe': _MOVES.format('translation_validation'),
    'omni_prod.skill_units.links_address.probe:probe': _MOVES.format('navigation_test'),
    'omni_prod.skill_units.links_anchor.probe:probe': _MOVES.format('navigation_test'),
    'omni_prod.skill_units.links_tel.probe:probe': _MOVES.format('navigation_test'),
    'omni_prod.skill_units.perf_blocking_script.probe:probe': _MOVES.format('frontend_performance_test'),
    'omni_prod.skill_units.perf_font_display.probe:probe': _MOVES.format('frontend_performance_test'),
    'omni_prod.skill_units.perf_font_preconnect.probe:probe': _MOVES.format('frontend_performance_test'),
    'omni_prod.skill_units.perf_hero_eager.probe:probe': _MOVES.format('frontend_performance_test'),
    'omni_prod.skill_units.perf_inline_image_weight.probe:probe': _MOVES.format('bundle_analysis'),
    'omni_prod.skill_units.perf_lazy_images.probe:probe': _MOVES.format('frontend_performance_test'),
    'omni_prod.skill_units.share_meta.probe:probe': _MOVES.format('opengraph_generation'),
    'omni_prod.skill_units.secrets_api_keys.probe:probe': _STALE,
    'omni_prod.skill_units.secrets_assignment.probe:probe': _STALE,
    'omni_prod.skill_units.secrets_bearer.probe:probe': _STALE,
    'omni_prod.skill_units.secrets_db_url.probe:probe': _STALE,
    'omni_prod.skill_units.secrets_private_key.probe:probe': _STALE,
}


# V10 step 4: each MASTER skill (skills_registry.py, 104) -> the Agent OS skills that are it. Checked like the MASTER
# agents (audit.master_findings): a MASTER word above the rule on these skills' statuses fails; one below is a held
# raise. A MASTER skill with no honest alias keeps its word: listed in MASTER_SKILL_NO_ALIAS when its word is PARTIAL
# (the only word that needs code), and otherwise left NOT_IMPLEMENTED with no Agent OS counterpart.
MASTER_SKILL_ALIASES: dict[str, tuple[str, ...]] = {
    'skill.software.plan': ('build_plan_generation',),
    'skill.software.architecture': ('stack_selection',),
    'skill.software.code.generate': ('file_create',),
    'skill.software.code.modify': ('file_modify',),
    'skill.software.dependencies.install': ('dependency_add',),
    'skill.software.test': ('unit_test_execution',),
    'skill.software.repair': ('repair_execution',),
    'skill.software.preview': ('preview_deploy',),
    'skill.software.deploy.web': ('production_deploy',),
    'skill.target.web': ('page_generation',),
    'skill.target.saas': ('page_generation', 'api_endpoint_generation', 'schema_generation'),
    'skill.target.backend': ('api_endpoint_generation',),
    'skill.target.database': ('schema_generation',),
    'skill.target.game.2d': ('game_loop_design',),
    'skill.target.automation': ('trigger_definition',),
    'skill.media.image.generate': ('text_to_image',),
    'skill.media.image.edit': ('image_edit',),
    'skill.media.image.remove_background': ('background_remove',),
    'skill.media.image.upscale': ('image_upscale',),
    'skill.media.audio.sfx': ('sound_effect_generation',),
    'skill.media.audio.music': ('music_generation',),
    'skill.media.audio.tts': ('text_to_speech',),
    'skill.media.audio.stt': ('speech_to_text',),
    'skill.media.video.generate': ('text_to_video',),
    'skill.media.video.lipsync': ('lip_sync',),
    'skill.media.video.captions': ('caption_generation',),
    'skill.media.film.storyboard': ('storyboard_generation',),
    'skill.media.film.shot_plan': ('shot_list_generation',),
    'skill.media.film.render': ('video_render',),
    'skill.integration.oauth': ('oauth_connector',),
    'skill.integration.webhook': ('webhook_connector',),
    'skill.integration.analytics': ('event_tracking',),
    'skill.publish.web': ('release_publish',),
    'skill.internal.requirements.clarify': ('smart_question_generation',),
    'skill.internal.capability.plan': ('dependency_analysis',),
    'skill.internal.cost.plan': ('cost_estimation',),
    'skill.internal.design.direct': ('design_system_generation',),
    'skill.internal.infrastructure.plan': ('deployment_architecture',),
    'skill.internal.integration.bind': ('api_connector_generation',),
    'skill.internal.game.design': ('game_concept',),
    'skill.internal.playtest': ('gameplay_test',),
    'skill.internal.visual_qa': ('desktop_view_test',),
    'skill.internal.performance_qa': ('frontend_performance_test',),
    'skill.internal.security_review': ('secret_detection', 'xss_check'),
    'skill.internal.compliance_review': ('copyright_risk_detection',),
    'skill.internal.cost_audit': ('reconciliation',),
    'skill.internal.release.gate': ('release_gate',),
}
MASTER_SKILL_NO_ALIAS: dict[str, str] = {
    'skill.software.build': 'the sandbox build has no Agent OS skill of its own (unit_test_execution runs the tests, '
                            'not the build); keeps its word',
    'skill.software.export': 'the ZIP export of a version has no Agent OS skill; keeps its word',
}


def _name(key: str) -> str:
    return key.replace('_', ' ').capitalize()


def _contract(category: str, key: str) -> SkillContract:
    agent, verifier, targets, cost, data, providers = _CAT[category]
    impl, evidence, gap = IMPL.get(key, ((), (), 'not implemented'))
    impl = impl + LINKS.get(key, ())
    return SkillContract(
        skill_key=key, name=_name(key), version='1', category=category,
        purpose=f'{_name(key)} for the {category} stage of a product build',
        unique_responsibility=f'only {_name(key).lower()}; composes with other {category} skills, never replaces them',
        when_used=f'when the approved contract needs {_name(key).lower()}',
        when_not_used='when the approved contract does not need it, or a cheaper skill already proved the result',
        trigger_conditions=(f'agent {agent} plans a task that requires {key}',),
        required_inputs=('approved build contract', 'task context'),
        optional_inputs=('previous attempt evidence',),
        outputs=(f'{key} result with evidence',),
        preconditions=('dependencies resolved AVAILABLE', 'budget reserved'),
        postconditions=('result recorded with evidence', 'verifier can re-check it'),
        dependencies=(),
        primary_agent=agent, secondary_agent='', verifier_agent=verifier,
        supported_targets=targets, providers=providers,
        cheap_provider=providers[0] if providers else '', standard_provider=providers[0] if providers else '',
        premium_provider=providers[-1] if providers else '', fallback_provider=providers[1] if len(providers) > 1 else '',
        estimated_cost_model=cost,
        permissions=('read approved contract', 'write task evidence'),
        security_constraints=('no secrets in prompts, logs or evidence', 'runs inside the isolated sandbox when executing code'),
        commercial_constraints=('COMMERCIAL_APPROVED providers only for paying customers',),
        data_policy=data, implementation_location=impl,
        verification_method='independent verifier agent + recorded evidence',
        quality_metrics=('pass/fail of its verification', 'cost', 'latency'),
        success_criteria=(f'{key} produced its output and the verifier accepted it',),
        failure_modes=('missing input', 'provider failure', 'verification rejected'),
        retry_policy='bounded by the build repair rounds and budget', fallback_policy='next approved provider or escalate',
        config=CONFIG_SKILLS.get(key, ()), blocked_by=BLOCKED_SKILLS.get(key, ''), evidence=evidence, gap=gap,
    )


SKILLS: tuple[SkillContract, ...] = tuple(_contract(cat, key) for cat, keys in TAXONOMY.items() for key in keys)
BY_KEY = {s.skill_key: s for s in SKILLS}
UNKNOWN_IMPL_KEYS = sorted(set(IMPL) - set(BY_KEY))
