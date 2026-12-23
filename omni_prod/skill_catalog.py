"""Master skills catalog (master directive 2026-10-09 §9), executable view.

Every skill named in §9 has an entry: its kind, the code that implements it
(or none -- then it is NOT_IMPLEMENTED, explicitly), its dependencies, the
evidence and the remaining gap. Status is computed by `registry_audit`, never
written here.

Kinds (§6):
  INSTRUCTION  guidance injected into a model prompt (injection is not proof
               the output complied)
  EXECUTABLE   code that performs the action
  VALIDATOR    code that checks an artifact or a running product
  WORKFLOW     an orchestration of other skills

Implementation targets are 'module:Symbol' or 'path:<file>'. Names follow §9;
where existing code serves a skill, it is named instead of re-implemented.
"""
from __future__ import annotations

from dataclasses import dataclass

from .runtime_bindings import Evidence, _FOUNDER_BUILD, _FOUNDER_CHANGE, _LIBRARY, _REHEARSAL, _E2E

INSTRUCTION, EXECUTABLE, VALIDATOR, WORKFLOW = 'INSTRUCTION', 'EXECUTABLE', 'VALIDATOR', 'WORKFLOW'


@dataclass(frozen=True)
class SkillSpec:
    key: str
    area: str
    kind: str
    implementation: tuple[str, ...] = ()
    depends: tuple[str, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    gap: str = ''
    skill_key: str = ''          # V10 step 3: the Agent OS skill this spec is, or '' with skill_key_reason
    skill_key_reason: str = ''


_BROWSER_DEPLOY = Evidence('live', 'deploy-worker run 37864475043', 'browser-probe PASS both ways on the host', 'd8a01fa',
                           'worker-host', ('working fixture passes', 'vanishing-message fixture caught'))
_DRAIN = Evidence('live', 'deploy-worker run 37862903906', 'drained 213 s for a running job', '51bb631', 'worker-host',
                  ('deploy waited for the running job',))
_RACE = Evidence('unit', 'tests/test_golden_mod_path_live_postgres.py::test_two_parallel_approvals_of_one_plan_create_one_build',
                 'live Postgres, two parallel approvals -> one build')
_QA_COUNT = Evidence('live', 'build-evidence run 37864934013', 'QA counted all-time $3.31', 'd8a01fa', 'worker-host',
                     ('recorded spend counted once per build',))
# Law 2 (2026-11-26): the green re-run of the probe; run 37814803770 (ff6b4f6) was red -- three of six models had no
# provider credit that day (tests/test_model_probe_runs.py).
_PROBE = Evidence('live', 'model-probe run 42527017456', 'all six catalog models answered OK (2026-11-08 and 2026-11-18)',
                  'f299889', 'worker-host', ('availability of each catalog model',))
_ZIP = Evidence('live', 'ZIP of v_0bc82ef7b33b4210 opened by the founder 2026-10-08 22:59', '', '3a4d822', 'workspace',
                ('export ZIP of a promoted version',))
_RESTORE = Evidence('unit', 'tests/test_golden_mod_path_live_postgres.py::test_restore_copies_the_spec_so_the_restored_version_can_be_modified')


def _s(key, area, kind, impl=(), depends=(), evidence=(), gap=''):
    return SkillSpec(key, area, kind, tuple(impl), tuple(depends), tuple(evidence), gap)


_NI = 'not implemented'

CATALOG: tuple[SkillSpec, ...] = (
    # Discovery
    _s('intent.parse', 'discovery', EXECUTABLE, ('omni_prod.product_architect:ProductArchitect',), (), (_FOUNDER_BUILD, _LIBRARY),
       'one pass, no conversation'),
    _s('domain.classify', 'discovery', EXECUTABLE, ('omni_prod.capability_planner:CapabilityPlanner',), ('intent.parse',), (_FOUNDER_BUILD,),
       'keyword based; "משחק" misread'),
    _s('requirements.extract', 'discovery', EXECUTABLE, ('omni_prod.autonomous_agents:ArchitectAgent',), ('intent.parse',),
       (_FOUNDER_BUILD, _FOUNDER_CHANGE)),
    _s('questions.select', 'discovery', EXECUTABLE, ('omni_prod.discovery:next_group',), ('requirements.extract',), (Evidence('unit', 'tests/test_discovery_and_approval.py'),),
       'deterministic question bank (web/business systems); not yet used by a founder'),
    _s('answers.merge', 'discovery', EXECUTABLE, ('omni_prod.discovery:answer',), ('questions.select',), (Evidence('unit', 'tests/test_discovery_and_approval.py'),)),
    _s('ambiguity.resolve', 'discovery', WORKFLOW, ('omni_prod.discovery:next_group', 'omni_prod.discovery:answer'),
       ('questions.select', 'answers.merge'), (Evidence('unit', 'tests/test_discovery_and_approval.py'),)),
    _s('contradiction.detect', 'discovery', VALIDATOR, ('omni_prod.discovery:contradictions',), ('requirements.extract',), (Evidence('unit', 'tests/test_discovery_and_approval.py'),),
       'one rule (no sign-in + personal data + outside users)'),
    _s('preferences.delegate', 'discovery', EXECUTABLE, ('omni_prod.discovery:answer',), ('questions.select',), (Evidence('unit', 'tests/test_discovery_and_approval.py'),)),
    _s('references.ingest', 'discovery', EXECUTABLE, (), (), (), _NI),
    _s('brief.summarize', 'discovery', EXECUTABLE, ('omni_prod.discovery:summary',), ('answers.merge',), (Evidence('unit', 'tests/test_discovery_and_approval.py'),)),
    _s('acceptance.define', 'discovery', EXECUTABLE, ('omni_prod.autonomous_agents:ArchitectAgent',), ('requirements.extract',),
       (_FOUNDER_BUILD,)),
    # Approval
    _s('brief.revise', 'approval', EXECUTABLE, ('omni_prod.brief_repository:PostgresBriefRepository.save',), ('brief.summarize',),
       (Evidence('unit', 'tests/test_discovery_and_approval.py'),)),
    _s('approval.bind', 'approval', EXECUTABLE, ('omni_prod.brief_repository:PostgresBriefRepository.create_approval',
                                                 'omni_prod.job_repository:PostgresBuildRepository.claim_contract_build'),
       ('brief.revise',), (_RACE, Evidence('unit', 'tests/test_discovery_and_approval.py'))),
    _s('approval.validate', 'approval', VALIDATOR, ('omni_prod.build_contract:BuildContract.verify_fingerprint',), ('approval.bind',),
       (_FOUNDER_BUILD,)),
    _s('approval.invalidate', 'approval', EXECUTABLE, ('omni_prod.brief_repository:PostgresBriefRepository.consume',),
       ('approval.bind',), (Evidence('unit', 'tests/test_discovery_and_approval.py'),)),
    _s('scope.diff', 'approval', EXECUTABLE, (), (), (), _NI),
    _s('change.classify', 'approval', EXECUTABLE, ('omni_prod.autonomous_agents:ChangeClassifierAgent',), (), (_FOUNDER_CHANGE,)),
    # Design
    _s('brand.profile', 'design', EXECUTABLE, (), (), (), _NI),
    _s('palette.propose', 'design', INSTRUCTION, ('omni_prod.skills_runtime:VISUAL_DESIGN',), (), (), 'model chooses; user not asked'),
    _s('typography.select', 'design', INSTRUCTION, ('omni_prod.skills_runtime:VISUAL_DESIGN',), (), (), 'model chooses; user not asked'),
    _s('design.tokens', 'design', VALIDATOR, ('omni_prod.skills_runtime:VISUAL_DESIGN',), ('palette.propose', 'typography.select'), (),
       'CSS heuristic only (not a design approval, §11)'),
    _s('screen.plan', 'design', EXECUTABLE, (), (), (), _NI),
    _s('states.define', 'design', INSTRUCTION, ('omni_prod.skills_runtime:UI_STATES',), (), ()),
    _s('responsive.verify', 'design', VALIDATOR, (), (), (), _NI + ' (static @media check only)'),
    _s('visual.compare', 'design', VALIDATOR, (), (), (), _NI),
    _s('accessibility.check', 'design', VALIDATOR, (), (), (), _NI),
    _s('locale.verify', 'design', INSTRUCTION, ('omni_prod.skills_runtime:TEXT_LOCALE',), (), ()),
    # Planning
    _s('capabilities.resolve', 'planning', EXECUTABLE, ('omni_prod.capability_planner:CapabilityPlanner',), ('requirements.extract',),
       (_FOUNDER_BUILD,)),
    _s('dependencies.close', 'planning', VALIDATOR, ('omni_prod.skills_registry:MasterSkillsRegistry.dependency_closure',),
       ('capabilities.resolve',), (Evidence('unit', 'tests/test_m495_skills_agents_registry.py'),)),
    _s('architecture.plan', 'planning', EXECUTABLE, ('omni_prod.autonomous_agents:ArchitectAgent',), ('capabilities.resolve',),
       (_FOUNDER_BUILD,), 'one fixed stack'),
    _s('api.contract', 'planning', EXECUTABLE, (), (), (), _NI),
    _s('data.schema', 'planning', EXECUTABLE, (), (), (), _NI),
    _s('tasks.graph', 'planning', WORKFLOW, (), (), (), _NI + ' (fixed pipeline)'),
    _s('risk.classify', 'planning', EXECUTABLE, (), (), (), _NI),
    # Code
    _s('repository.inspect', 'code', EXECUTABLE, ('omni_prod.workspace:PostgresProjectWorkspace',), (), (_FOUNDER_CHANGE,)),
    _s('context.select', 'code', EXECUTABLE, (), (), (), _NI + ' (whole repository is sent)'),
    _s('code.generate', 'code', EXECUTABLE, ('omni_prod.autonomous_agents:GeneratorAgent',), ('architecture.plan', 'approval.validate'),
       (_FOUNDER_BUILD, _LIBRARY, _REHEARSAL)),
    _s('code.patch', 'code', EXECUTABLE, ('omni_prod.autonomous_agents:RepairAgent',), ('tests.run',), (_FOUNDER_BUILD,),
       'rewrites the repository, not a minimal patch'),
    _s('frontend.build', 'code', EXECUTABLE, ('omni_prod.autonomous_agents:GeneratorAgent',), ('code.generate',), (_FOUNDER_BUILD,)),
    _s('backend.build', 'code', EXECUTABLE, ('omni_prod.autonomous_agents:GeneratorAgent',), ('code.generate',), (_FOUNDER_BUILD,)),
    _s('dependencies.lock', 'code', VALIDATOR, ('omni_prod.dependency_policy:DependencyGateExecutor',), (), (_FOUNDER_BUILD,),
       'allowlist gate (no install step)'),
    _s('diff.review', 'code', VALIDATOR, ('omni_prod.product_review:ProductReviewExecutor',), ('code.generate',),
       (Evidence('live', 'golden-rehearsal run 37841459920', 'QA review round 1, 0 blocking', 'dbd1232', 'worker-host',
                 ('model review of the code',)),), 'reviews the whole code, not a diff'),
    # Data
    _s('migration.create', 'data', EXECUTABLE, (), (), (), _NI + ' (generated apps)'),
    _s('migration.verify', 'data', VALIDATOR, (), (), (), _NI),
    _s('data.constraints', 'data', INSTRUCTION, ('omni_prod.skills_runtime:DATA_INTEGRITY',), (), (_LIBRARY,),
       'library build: duplicate member answered 409'),
    _s('data.persistence.verify', 'data', VALIDATOR, ('omni_prod.preview_durability:selftest',
                                                      'omni_prod.preview_runtime:DockerPreviewProvider.ensure_data_dir'), (),
       (Evidence('unit', 'tests/test_preview_data_durability.py', 'per-project data dir, scratch copy for acceptance, '
                 'self-test logic'),),
       'previews only (one directory per project on the preview host); no backup, no size quota, '
       'no schema migration of old data'),
    _s('data.backup', 'data', EXECUTABLE, (), (), (), _NI),
    _s('data.restore', 'data', EXECUTABLE, (), (), (), _NI),
    _s('tenant.isolation.verify', 'data', VALIDATOR, (), (), (), _NI + ' (generated apps)'),
    # Identity and connections
    _s('auth.configure', 'identity', EXECUTABLE, (), (), (), _NI + ' (generated apps)'),
    _s('authorization.verify', 'identity', VALIDATOR, (), (), (), _NI),
    _s('secrets.resolve', 'identity', EXECUTABLE, (), (), (), _NI + ' (generated apps)'),
    _s('integration.configure', 'identity', EXECUTABLE, (), (), (), _NI),
    _s('integration.probe', 'identity', VALIDATOR, ('omni_prod.model_probe:probe',), (), (_PROBE,), 'model providers only'),
    _s('webhook.verify', 'identity', VALIDATOR, (), (), (), _NI),
    _s('connection.revoke', 'identity', EXECUTABLE, (), (), (), _NI),
    _s('binding.validate', 'identity', VALIDATOR, (), (), (), _NI),
    # Execution
    _s('sandbox.prepare', 'execution', EXECUTABLE, ('omni_prod.sandbox:build_docker_command',), (), (_FOUNDER_BUILD,)),
    _s('app.start', 'execution', VALIDATOR, ('omni_prod.preview_smoke:PreviewReadyExecutor',), ('sandbox.prepare',), (_FOUNDER_BUILD,)),
    _s('runtime.readiness', 'execution', VALIDATOR, ('omni_prod.preview_runtime:DockerPreviewProvider',), ('app.start',),
       (_FOUNDER_BUILD,)),
    _s('task.checkpoint', 'execution', EXECUTABLE, (), (), (), _NI),
    _s('task.resume', 'execution', EXECUTABLE, (), ('task.checkpoint',), (), _NI),
    _s('task.cancel', 'execution', EXECUTABLE, ('omni_prod.build_control:BuildControl',
                                               'omni_prod.job_repository:PostgresBuildRepository.request_cancel'), (),
       (Evidence('unit', 'tests/test_build_cancel_and_log.py', 'queued cancelled at once; running stops before the next '
                 'model call or test run; foreign tenant refused (live Postgres)'),),
       'builds only (not modifications); stops at a step boundary, not inside a model call'),
    _s('operation.deduplicate', 'execution', EXECUTABLE, ('omni_prod.job_repository:PostgresBuildRepository.claim_contract_build',),
       (), (_RACE,)),
    _s('effects.compensate', 'execution', EXECUTABLE, ('omni_prod.maintenance:run_once',), (), (),
       'janitor releases reservations of lost builds; nothing else'),
    _s('resources.cleanup', 'execution', EXECUTABLE, ('omni_prod.sandbox:sweep_stale_containers', 'omni_prod.maintenance:run_once'),
       (), (Evidence('unit', 'tests/test_sandbox_cleanup.py'),)),
    # Quality
    _s('tests.plan', 'quality', EXECUTABLE, ('omni_prod.autonomous_agents:ArchitectAgent',), ('acceptance.define',), (_FOUNDER_BUILD,)),
    _s('tests.run', 'quality', VALIDATOR, ('omni_prod.remote_sandbox:RemoteSandboxRepositoryExecutor',), ('sandbox.prepare',),
       (_FOUNDER_BUILD, _REHEARSAL)),
    _s('api.behavior.verify', 'quality', VALIDATOR, ('omni_prod.web_saas_acceptance:WebSaaSAcceptanceRunner',
                                                     'omni_prod.behavior_acceptance:BehaviorAcceptanceExecutor'),
       ('runtime.readiness',),
       (_LIBRARY, Evidence('unit', 'tests/test_behavior_acceptance_in_build.py',
                           'in-build run against a real started app; 400 becomes repairable evidence; '
                           'requirements-aware scope')),
       'in-build gate not yet seen inside a real build'),
    _s('browser.flow.verify', 'quality', VALIDATOR, ('omni_prod.browser_probe:BrowserFlowExecutor',), ('app.start',),
       (_BROWSER_DEPLOY, Evidence('unit', 'tests/test_browser_probe.py')), 'not yet inside a founder build'),
    _s('visual.inspect', 'quality', VALIDATOR, (), ('browser.flow.verify',), (), _NI + ' (no screenshots)'),
    _s('security.negative_test', 'quality', VALIDATOR, ('omni_prod.security_testing:hostile_repository_scan',), (), (_FOUNDER_BUILD,),
       'static scan only'),
    _s('failure.reproduce', 'quality', EXECUTABLE, (), (), (), _NI),
    _s('repair.patch', 'quality', EXECUTABLE, ('omni_prod.autonomous_agents:RepairAgent',), ('tests.run',),
       (Evidence('live', 'golden-rehearsal run 37814985551', '5 repair rounds converged', 'ff6b4f6', 'worker-host',
                 ('failing tests repaired',)),)),
    _s('regression.verify', 'quality', VALIDATOR, ('omni_prod.remote_sandbox:RemoteSandboxRepositoryExecutor',), ('tests.run',),
       (_FOUNDER_CHANGE,), 'reruns the version\'s own tests'),
    # Delivery
    _s('artifact.commit', 'delivery', EXECUTABLE, ('omni_prod.workspace:PostgresProjectWorkspace',), (), (_FOUNDER_BUILD,)),
    _s('version.restore', 'delivery', EXECUTABLE, ('omni_prod.spec_repository:restore_version_with_spec',), (), (_RESTORE,)),
    _s('preview.verify', 'delivery', VALIDATOR, ('omni_prod.preview_repository:PostgresPreviewRepository',),
       ('runtime.readiness', 'api.behavior.verify'), (_LIBRARY,), 'acceptance recording fixed 2026-10-09'),
    _s('project.export', 'delivery', EXECUTABLE, ('omni_prod.storage:S3ArtifactStore',), ('artifact.commit',), (_ZIP,)),
    _s('release.prepare', 'delivery', WORKFLOW, (), (), (), _NI),
    _s('deployment.publish', 'delivery', EXECUTABLE, (), ('release.prepare',), (), _NI + ' (promote is in memory only)'),
    _s('deployment.verify', 'delivery', VALIDATOR, (), ('deployment.publish',), (), _NI),
    _s('deployment.rollback', 'delivery', EXECUTABLE, (), ('deployment.publish',), (), _NI),
    _s('handover.generate', 'delivery', EXECUTABLE, (), (), (), _NI),
    # Cost
    _s('cost.quote', 'cost', EXECUTABLE, ('path:omni_prod/investor_app.py', 'omni_prod.build_cost_plan:build_economics_quote'), (), (_FOUNDER_BUILD,)),
    _s('budget.reserve', 'cost', EXECUTABLE, ('omni_prod.subscription_store:PostgresSubscriptionService', 'omni_prod.qa_budget:authorize_qa_build'),
       ('cost.quote',), (_FOUNDER_BUILD, _QA_COUNT)),
    _s('usage.record', 'cost', EXECUTABLE, ('omni_prod.routed_gateway:RoutedModelGateway',), (), (_QA_COUNT,),
       'tokens x catalog price, not supplier-confirmed'),
    _s('cost.estimate', 'cost', EXECUTABLE, ('omni_prod.rehearsal:cost_projection',), (), ()),
    _s('cost.reconcile', 'cost', VALIDATOR, (), ('usage.record',), (), _NI + ' (no supplier invoice)'),
    _s('budget.settle', 'cost', EXECUTABLE, ('omni_prod.subscription_store:PostgresSubscriptionService',), ('budget.reserve',),
       (_FOUNDER_BUILD,)),
    _s('margin.calculate', 'cost', EXECUTABLE, (), (), (), _NI),
    _s('budget.guard', 'cost', VALIDATOR, ('omni_prod.routed_gateway:RoutedModelGateway', 'omni_prod.qa_budget:authorize_qa_build'),
       ('budget.reserve',), (_QA_COUNT, Evidence('unit', 'tests/test_qa_budget.py'))),
    # Assets
    _s('assets.plan', 'assets', EXECUTABLE, (), (), (), _NI),
    _s('image.generate', 'assets', EXECUTABLE, ('omni_prod.providers.image_provider:PredictionImageProvider',), (),
       (Evidence('unit', 'tests/test_replicate_image_test.py'),), 'no image generated live; not on the build path'),
    _s('image.edit', 'assets', EXECUTABLE, (), (), (), _NI),
    _s('image.cutout', 'assets', EXECUTABLE, (), (), (), _NI),
    _s('asset.inspect', 'assets', VALIDATOR, (), (), (), _NI),
    _s('consistency.verify', 'assets', VALIDATOR, (), (), (), _NI),
    _s('asset.store', 'assets', EXECUTABLE, (), (), (), _NI),
    _s('provenance.record', 'assets', EXECUTABLE, (), (), (), _NI + ' (provenance.json is written for code builds only)'),
) + tuple(
    _s(key, area, kind, (), (), (), _NI) for area, kind, keys in (
        ('media', EXECUTABLE, ('script.write', 'storyboard.create', 'shots.plan', 'video.generate', 'voice.generate',
                               'speech.transcribe', 'music.generate', 'captions.align', 'timeline.compose', 'media.render',
                               'media.verify', 'media.export')),
        ('games', EXECUTABLE, ('game.rules', 'engine.select', 'scene.build', 'controls.bind', 'physics.configure',
                               'levels.generate', 'save.load', 'game.playtest', 'multiplayer.sync', 'game.performance')),
        ('automation', EXECUTABLE, ('trigger.configure', 'workflow.execute', 'schedule.configure', 'connector.invoke',
                                    'automation.replay', 'agent.configure', 'memory.configure', 'agent.evaluate')),
        ('extension', EXECUTABLE, ('skill.propose', 'skill.implement', 'skill.evaluate', 'verification.refresh',
                                   'readiness.audit')),
    ) for key in keys
) + (
    _s('registry.audit', 'extension', VALIDATOR, ('omni_prod.registry_audit:audit',), (), (Evidence('unit', 'tests/test_registry_audit.py'),)),
    _s('provider.benchmark', 'extension', VALIDATOR, ('omni_prod.model_probe:probe',), (), (_PROBE,), 'availability only, no quality benchmark'),
)

# V10 step 3 (docs/design/agents-skills-single-source.md): the Agent OS skill (agent_os.skills, key `skill_key`)
# each spec is. A spec names one only where both cite the same code, or neither cites any (the test checks it):
# otherwise a later step would derive this spec's status from code it does not run. Every other spec names none
# and says why; "nearest X shares no code" is a finding: the two lists cite different code for the same skill.
_SKILL_KEYS: dict[str, str] = {
    'intent.parse': 'intent_classification',
    'questions.select': 'smart_question_generation',
    'answers.merge': 'safe_default_selection',
    'ambiguity.resolve': 'ambiguity_detection',
    'preferences.delegate': 'safe_default_selection',
    'acceptance.define': 'acceptance_criteria_generation',
    'palette.propose': 'design_token_generation',
    'typography.select': 'design_system_generation',
    'design.tokens': 'design_token_generation',
    'screen.plan': 'wireframe_generation',
    'states.define': 'empty_state_design',
    'locale.verify': 'hebrew_localization',
    'risk.classify': 'risk_identification',
    'code.generate': 'file_create',
    'code.patch': 'file_modify',
    'frontend.build': 'page_generation',
    'backend.build': 'api_endpoint_generation',
    'dependencies.lock': 'dependency_add',
    'migration.create': 'migration_generation',
    'data.constraints': 'data_integrity_validation',
    'data.persistence.verify': 'persistence_verification',
    'authorization.verify': 'authorization_enforcement',
    'integration.configure': 'api_connector_generation',
    'webhook.verify': 'webhook_receiver',
    'binding.validate': 'credential_validation',
    'app.start': 'page_load_test',
    'runtime.readiness': 'preview_prepare',
    'task.cancel': 'job_cancel',
    'tests.run': 'unit_test_execution',
    'api.behavior.verify': 'behavioral_acceptance_test',
    'browser.flow.verify': 'browser_acceptance_test',
    'repair.patch': 'minimal_patch_generation',
    'artifact.commit': 'artifact_commit',
    'release.prepare': 'release_candidate_validation',
    'deployment.publish': 'production_deploy',
    'cost.quote': 'build_quote',
    'budget.reserve': 'credit_reservation',
    'image.generate': 'text_to_image',
    'image.edit': 'image_edit',
    'image.cutout': 'background_remove',
    'consistency.verify': 'brand_consistency',
    'script.write': 'script_generation',
    'storyboard.create': 'storyboard_generation',
    'shots.plan': 'shot_list_generation',
    'video.generate': 'text_to_video',
    'voice.generate': 'text_to_speech',
    'speech.transcribe': 'speech_to_text',
    'music.generate': 'music_generation',
    'captions.align': 'caption_generation',
    'timeline.compose': 'video_composition',
    'media.render': 'video_render',
    'media.verify': 'video_quality_check',
    'game.rules': 'genre_rules',
    'controls.bind': 'player_input',
    'physics.configure': 'physics_2d',
    'levels.generate': 'level_system',
    'save.load': 'save_system',
    'game.playtest': 'gameplay_test',
    'trigger.configure': 'trigger_definition',
    'schedule.configure': 'schedule_definition',
    'connector.invoke': 'api_connector_generation',
    'automation.replay': 'workflow_audit',
}
_NO_SKILL_KEY: dict[str, str] = {
    'domain.classify': 'nearest intent_classification shares no code: this spec cites capability_planner.CapabilityPlanner; intent_classification cites product_architect.ProductArchitect',
    'requirements.extract': 'nearest requirement_extraction shares no code: this spec cites autonomous_agents.ArchitectAgent; requirement_extraction cites discovery.requirements_text, product_architect.ProductArchitect, skills_runtime.REQUEST_FIDELITY',
    'contradiction.detect': 'its code (discovery.contradictions) is cited by no Agent OS skill',
    'references.ingest': 'this spec has no code, and no Agent OS skill was matched to it',
    'brief.summarize': 'its code (discovery.summary) is cited by no Agent OS skill',
    'brief.revise': 'its code (brief_repository.PostgresBriefRepository.save) is cited by no Agent OS skill',
    'approval.bind': 'its code (brief_repository.PostgresBriefRepository.create_approval, job_repository.PostgresBuildRepository.claim_contract_build) is cited by no Agent OS skill',
    'approval.validate': 'its code (build_contract.BuildContract.verify_fingerprint) is cited by no Agent OS skill',
    'approval.invalidate': 'its code (brief_repository.PostgresBriefRepository.consume) is cited by no Agent OS skill',
    'scope.diff': 'nearest scope_detection shares no code: this spec cites no code; scope_detection cites discovery.detection_text, product_architect.ProductArchitect',
    'change.classify': 'its code (autonomous_agents.ChangeClassifierAgent) is cited by no Agent OS skill',
    'brand.profile': 'this spec has no code, and no Agent OS skill was matched to it',
    'responsive.verify': 'nearest responsive_test shares no code: this spec cites no code; responsive_test cites visual_qa.VisualQAExecutor',
    'visual.compare': 'this spec has no code, and no Agent OS skill was matched to it',
    'accessibility.check': 'nearest contrast_test shares no code: this spec cites no code; contrast_test cites visual_qa.VisualQAExecutor, skill_units.a11y_contrast.probe.probe',
    'capabilities.resolve': 'nearest capability_closure shares no code: this spec cites capability_planner.CapabilityPlanner; capability_closure cites agent_os.resolver.resolve',
    'dependencies.close': 'nearest capability_closure shares no code: this spec cites skills_registry.MasterSkillsRegistry.dependency_closure; capability_closure cites agent_os.resolver.resolve',
    'architecture.plan': 'nearest stack_selection shares no code: this spec cites autonomous_agents.ArchitectAgent; stack_selection cites product_architect.ProductArchitect',
    'api.contract': 'nearest api_contract_design shares no code: this spec cites no code; api_contract_design cites autonomous_agents.ArchitectAgent, skills_runtime.API_DESIGN',
    'data.schema': 'nearest data_model_design shares no code: this spec cites no code; data_model_design cites autonomous_agents.ArchitectAgent, skills_runtime.DATA_MODEL',
    'tasks.graph': 'nearest task_decomposition shares no code: this spec cites no code; task_decomposition cites agent_os.runtime.AgentRuntime',
    'repository.inspect': 'shares code with artifact_commit, rollback_point_create, version_create, which do other work',
    'context.select': 'this spec has no code, and no Agent OS skill was matched to it',
    'diff.review': 'shares code with xss_check, which do other work',
    'migration.verify': 'nearest migration_validation shares no code: this spec cites no code; migration_validation cites migrate.main, path.infra/staging/verify_neon_bootstrap.py',
    'data.backup': 'nearest database_backup shares no code: this spec cites no code; database_backup cites backup.upload, path..github/workflows/backup-restore.yml',
    'data.restore': 'nearest restore_database shares no code: this spec cites no code; restore_database cites path..github/workflows/backup-restore.yml',
    'tenant.isolation.verify': 'nearest data_isolation shares no code: this spec cites no code; data_isolation cites preview_runtime.project_data_dir',
    'auth.configure': 'this spec has no code, and no Agent OS skill was matched to it',
    'secrets.resolve': 'this spec has no code, and no Agent OS skill was matched to it',
    'integration.probe': 'nearest integration_health_check shares no code: this spec cites model_probe.probe; integration_health_check cites no code',
    'connection.revoke': 'this spec has no code, and no Agent OS skill was matched to it',
    'sandbox.prepare': 'its code (sandbox.build_docker_command) is cited by no Agent OS skill',
    'task.checkpoint': 'this spec has no code, and no Agent OS skill was matched to it',
    'task.resume': 'nearest job_resume shares no code: this spec cites no code; job_resume cites maintenance.recover_lost_running, build_checkpoint.CheckpointWriter',
    'operation.deduplicate': 'nearest idempotency shares no code: this spec cites job_repository.PostgresBuildRepository.claim_contract_build; idempotency cites no code',
    'effects.compensate': 'its code (maintenance.run_once) is cited by no Agent OS skill',
    'resources.cleanup': 'its code (sandbox.sweep_stale_containers, maintenance.run_once) is cited by no Agent OS skill',
    'tests.plan': 'nearest unit_test_generation shares no code: this spec cites autonomous_agents.ArchitectAgent; unit_test_generation cites autonomous_agents.GeneratorAgent, skills_runtime.TEST_DESIGN',
    'visual.inspect': 'this spec has no code, and no Agent OS skill was matched to it',
    'security.negative_test': 'shares code with secret_detection, which do other work',
    'failure.reproduce': 'nearest failure_classification shares no code: this spec cites no code; failure_classification cites attempt_ledger.classify_execution',
    'regression.verify': 'nearest regression_test shares no code: this spec cites remote_sandbox.RemoteSandboxRepositoryExecutor; regression_test cites agent_os.meta.regression_guardian',
    'version.restore': 'nearest restore_project shares no code: this spec cites spec_repository.restore_version_with_spec; restore_project cites backup.verify',
    'preview.verify': 'nearest preview_health_check shares no code: this spec cites preview_repository.PostgresPreviewRepository; preview_health_check cites preview_runtime.wait_until_healthy',
    'project.export': 'its code (storage.S3ArtifactStore) is cited by no Agent OS skill',
    'deployment.verify': 'nearest deployment_verification shares no code: this spec cites no code; deployment_verification cites postdeploy_checks.main',
    'deployment.rollback': 'nearest deployment_rollback shares no code: this spec cites no code; deployment_rollback cites path.STATUS.md',
    'handover.generate': 'this spec has no code, and no Agent OS skill was matched to it',
    'usage.record': 'nearest usage_metering shares no code: this spec cites routed_gateway.RoutedModelGateway; usage_metering cites attempt_ledger.metered_cost',
    'cost.estimate': 'nearest cost_estimation shares no code: this spec cites rehearsal.cost_projection; cost_estimation cites build_cost_plan.build_economics_quote',
    'cost.reconcile': 'nearest reconciliation shares no code: this spec cites no code; reconciliation cites qa_budget.qa_used_usd',
    'budget.settle': 'nearest credit_settlement shares no code: this spec cites subscription_store.PostgresSubscriptionService; credit_settlement cites worker_tasks.resolve_m5_billing',
    'margin.calculate': 'nearest margin_calculation shares no code: this spec cites no code; margin_calculation cites economics_report.compute',
    'budget.guard': 'nearest budget_guard shares no code: this spec cites routed_gateway.RoutedModelGateway, qa_budget.authorize_qa_build; budget_guard cites model_policy.authorize_model_call',
    'assets.plan': 'this spec has no code, and no Agent OS skill was matched to it',
    'asset.inspect': 'nearest image_quality_check shares no code: this spec cites no code; image_quality_check cites providers.image_provider.sniff_image',
    'asset.store': 'this spec has no code, and no Agent OS skill was matched to it',
    'provenance.record': 'this spec has no code, and no Agent OS skill was matched to it',
    'media.export': 'this spec has no code, and no Agent OS skill was matched to it',
    'engine.select': 'this spec has no code, and no Agent OS skill was matched to it',
    'scene.build': 'this spec has no code, and no Agent OS skill was matched to it',
    'multiplayer.sync': 'this spec has no code, and no Agent OS skill was matched to it',
    'game.performance': 'this spec has no code, and no Agent OS skill was matched to it',
    'workflow.execute': 'this spec has no code, and no Agent OS skill was matched to it',
    'agent.configure': 'this spec has no code, and no Agent OS skill was matched to it',
    'memory.configure': 'this spec has no code, and no Agent OS skill was matched to it',
    'agent.evaluate': 'this spec has no code, and no Agent OS skill was matched to it',
    'skill.propose': 'this spec has no code, and no Agent OS skill was matched to it',
    'skill.implement': 'this spec has no code, and no Agent OS skill was matched to it',
    'skill.evaluate': 'this spec has no code, and no Agent OS skill was matched to it',
    'verification.refresh': 'this spec has no code, and no Agent OS skill was matched to it',
    'readiness.audit': 'this spec has no code, and no Agent OS skill was matched to it',
    'registry.audit': 'its code (registry_audit.audit) is cited by no Agent OS skill',
    'provider.benchmark': 'nearest provider_quality_compare shares no code: this spec cites model_probe.probe; provider_quality_compare cites routed_gateway.RoutedModelGateway',
}
# Mapped specs whose own code the Agent OS skill does not cite (the review of 851115e4): listed, so a later step does
# not read the Agent OS status as covering this code too.
_SKILL_KEY_UNCOVERED: dict[str, tuple[str, ...]] = {
    'ambiguity.resolve': ('omni_prod.discovery:answer',),
    'data.persistence.verify': ('omni_prod.preview_runtime:DockerPreviewProvider.ensure_data_dir',),
    'cost.quote': ('path:omni_prod/investor_app.py',),
    'budget.reserve': ('omni_prod.qa_budget:authorize_qa_build',),
}

# Built field by field, not with dataclasses.replace (scripts/resolve_evidence_runs.py reads replace as building records).
CATALOG = tuple(SkillSpec(s.key, s.area, s.kind, s.implementation, s.depends, s.evidence, s.gap,
                          _SKILL_KEYS.get(s.key, ''), _NO_SKILL_KEY.get(s.key, '')) for s in CATALOG)

BY_KEY = {s.key: s for s in CATALOG}
assert len(BY_KEY) == len(CATALOG), 'duplicate skill key'
_E2E_USED = _E2E  # kept importable for future entries


def skill_key_findings(catalog=None, skills=None) -> list[str]:
    """Why a spec's `skill_key` or its reason would be wrong; empty when right. Imports Agent OS lazily."""
    from .agent_catalog import same_symbol, shares_code as shares
    if skills is None:
        from .agent_os.skills import BY_KEY as agent_os
        skills = {k: tuple(v.implementation_location) for k, v in agent_os.items()}
    catalog = CATALOG if catalog is None else catalog
    out = [f'{k}: mapped in skill_catalog but not a spec' for k in
           sorted((set(_SKILL_KEYS) | set(_NO_SKILL_KEY) | set(_SKILL_KEY_UNCOVERED)) - {s.key for s in catalog})]
    for s in catalog:
        if s.skill_key and s.skill_key_reason:
            out.append(f'{s.key}: a skill_key and a reason for having none')
        elif not s.skill_key and not s.skill_key_reason.strip():
            out.append(f'{s.key}: no skill_key and no reason')
        elif s.skill_key and s.skill_key not in skills:
            out.append(f'{s.key}: unknown skill_key {s.skill_key}')
        elif s.skill_key and (s.implementation or skills[s.skill_key]) and not shares(s.implementation, skills[s.skill_key]):
            out.append(f'{s.key}: {s.skill_key} shares no code with it')
        elif s.skill_key:
            uncovered = tuple(x for x in s.implementation if not any(same_symbol(x, y) for y in skills[s.skill_key]))
            if uncovered != _SKILL_KEY_UNCOVERED.get(s.key, ()):
                out.append(f'{s.key}: code {uncovered} not cited by {s.skill_key}; _SKILL_KEY_UNCOVERED says '
                           f'{_SKILL_KEY_UNCOVERED.get(s.key, ())}')
        else:
            out += _reason_findings(s, skills, shares)
    return out


def _reason_findings(s, skills, shares) -> list[str]:
    """The reason for no skill_key must say what the code says (the review of 851115e4)."""
    r = s.skill_key_reason
    sharers = sorted(k for k, v in skills.items() if shares(s.implementation, v))
    if r.startswith('nearest '):
        k = r.split()[1]
        return [] if k in skills and not shares(s.implementation, skills[k]) else [f'{s.key}: "{r[:40]}..." is not true']
    if r.startswith('shares code with '):
        named = r[len('shares code with '):].split(', which')[0].split(', ')
        return [] if sharers and named == sharers else [f'{s.key}: shares code with {sharers}, not {named}']
    if r.startswith('its code ('):
        return [] if s.implementation and not sharers else [f'{s.key}: says its code is cited by no Agent OS skill']
    if r.startswith('this spec has no code'):
        return [] if not s.implementation else [f'{s.key}: says it has no code']
    return [f'{s.key}: a reason the check does not know: {r[:40]}']
