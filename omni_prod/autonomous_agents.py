from __future__ import annotations
import json
import os

from .project_manifest import MANIFEST_SHAPE
from .model_gateway import OpenAICompatibleGateway
from .product_spec import ProductSpec
from .repository_patch import parse_patch
from .change_policy import ChangeAssessment
from .web_saas_acceptance import scope_rule_text
from .dependency_policy import GENERATED_RUNTIME, GENERATION_CONSTRAINTS
from .skills_runtime import guidance_for
from .skill_selection import SkillContext
from .skills_runtime import REQUEST_FIDELITY_GUIDANCE

# Founder build "חגית" (2026-10-11): the generator only sees the ProductSpec, so a content-only requirement must be
# explained to every model role, otherwise it still builds CRUD to satisfy a platform floor that does not apply.
CONTENT_ONLY_RULES = (
    'CONTENT-ONLY websites: when a requirement says "CONTENT-ONLY website", this overrides every instruction above '
    'about JSON endpoints, databases, sign-in, roles and record creation. Build a static or server-rendered page with the '
    'standard library only: GET / (also the health_path) returns the complete HTML (dir="rtl" for Hebrew) with the approved '
    'content, prices, links and logo text exactly as given, a viewport meta tag and responsive CSS (media queries). '
    'Do NOT add a database, login, forms that store anything, /api/* record endpoints or any create/update/delete behaviour, '
    'and do not invent such features to satisfy a check. A WhatsApp contact is a plain https://wa.me/... link, not an integration. '
    'In web_saas_acceptance list only the kinds data_read (GET / asserting real approved text with expect_text_contains), '
    'responsive (GET / asserting the viewport meta) and api_smoke (GET on health_path expecting 200); omit auth, role, '
    'data_create, data_update, data_delete and integration; every acceptance id must be attached to a step of one of those kinds '
    'that really checks it (an id attached only to an omitted kind stays uncovered and fails the build). '
)

_ARCHITECT_BASE = (
    "You are Omni Architect. Convert the user's product request to strict JSON. "
    "Return only JSON with title, summary, stack, requirements, acceptance. "
    # Founder feedback 2026-10-07: a Hebrew request produced an English
    # title/summary/requirements, shown to the customer as "what was built".
    # Golden E2E #1 build bld_85cc573b473341e9b3f10d248d743ff1 failed after five
    # repair rounds on criteria no sandbox test can check (Lighthouse score,
    # coverage percentage, browser localStorage, a JavaScript confirm dialog).
    "Every acceptance criterion must be checkable by an automated pytest test that runs in a sandbox with only the "
    "Python standard library, no browser and no network: phrase it through the app's HTTP responses (status codes, "
    "JSON, or text/elements present in the served HTML). Do not write criteria about Lighthouse or performance "
    "scores, test-coverage percentages, load tests, browser storage, visual appearance or JavaScript dialogs. "
    # Rehearsal 2026-10-08: "an SQL-injection attempt returns 400/500" contradicted
    # correct behaviour (parameterised queries store the text and answer 200).
    "Security criteria describe safe handling, not an error code: e.g. a name containing quotes or SQL is "
    "stored and shown as plain text and no other data changes. "
    "Use 3 to 6 acceptance criteria for a small product. "
    # Run 39313029465 (2026-10-19): a score converted with int() accepted 2.9 and true.
    "Numeric input: for every number the product accepts from the user, say in the requirement whether it is a whole "
    "number or a decimal, and add an acceptance criterion that a wrong value (e.g. 2.9 for a whole number, or "
    "true/false) answers 400 with a readable message, never 500 and never a different stored number. "
    "Write title, summary, every requirement text and every acceptance text in the same language as the "
    "user's request (Hebrew request -> Hebrew text); keep ids, keys, kinds and stack names as specified. "
    # Golden E2E #1 on Preview (2026-10-07): without the exact shape the model
    # invented its own keys and the spec was rejected ("requirement id/text
    # required"). These are the keys ProductSpec.from_dict reads.
    'Use exactly this shape and these keys: {"title": "...", "summary": "...", "stack": ["..."], '
    '"requirements": [{"id": "R1", "text": "...", "kind": "functional", "mandatory": true}], '
    '"acceptance": [{"id": "A1", "requirement_id": "R1", "text": "..."}]}. '
    'kind is one of functional, quality, security, data, deployment. Requirement ids and acceptance ids are unique; '
    'every acceptance requirement_id names an existing requirement id. '
    "Every mandatory requirement must have at least one acceptance criterion. Include explicit quality, security, data and deployment requirements when relevant. "
    "Design for international use, accessibility, responsive behavior, safe secrets, observability and testability rather than a toy demo."
    + CONTENT_ONLY_RULES
)
_ARCHITECT_SYSTEM = _ARCHITECT_BASE + guidance_for('architect')   # the whole prompt; skill_selection composes the per-build one
_GENERATOR_BASE = (
    'You are Omni Code Generator. Return only JSON: '
    '{"files":[{"path":"...","content":"..."}]}. '
    'Generate a coherent runnable repository. Include .omni/project.json with build '
    'commands and verification commands mapped to acceptance_ids. Commands must be argv arrays, not shell strings. '
    + MANIFEST_SHAPE +
    # M3 Revision 2: versioned preview contract, parsed by
    # preview_runtime.parse_preview_contract(). Build/verify keys are unchanged
    # (ProjectManifest ignores unknown keys).
    'The same .omni/project.json must also declare the running-preview contract exactly as: '
    f'"schema_version": 2, "runtime": "{GENERATED_RUNTIME}" (the only runtime a build may declare: the sandbox has no Node, so "node:20-slim" or any node runtime fails as UNSUPPORTED_DEPENDENCY), '
    '"start": argv array that starts the app server, "port": integer the server listens on, '
    '"health_path": URL path that returns HTTP 200 once the app is ready (e.g. "/"). '
    'The preview container runs "start" from the repository root as committed: no install step runs first, '
    'the filesystem is read-only except /tmp, it runs as an unprivileged user, and it must listen on 0.0.0.0 '
    'at "port" (also provided as the PORT environment variable). Prefer a start command that needs only the '
    'runtime standard library. GET / must serve the complete user interface as an HTML page (forms, buttons, '
    'tables, in the language of the request, dir="rtl" for Hebrew) that calls JSON endpoints served by the same '
    'app; a health string or placeholder at / is rejected. Automated tests must exercise the HTTP endpoints and '
    'the served page (start the server on a free port in the test, or call the handler), not only internal '
    'classes, so every acceptance criterion is checked through the product as a user reaches it. '
    'Every product here is a website or web app, so the preview keys are required; '
    'the platform starts the app in the sandbox and checks health_path before accepting the build. '
    'For a Web/SaaS product, the same .omni/project.json must also include a data-driven "web_saas_acceptance" object. '
    'It must contain "product_family":"managed_web_saas_v1", "required_kinds" listing the kinds this product really has from auth, role, data_create, data_read, data_update, data_delete, integration, responsive, api_smoke (auth and role only when the product has sign-in or roles), and non-empty "personas". '
    + scope_rule_text() +
    # Decision 2026-10-07 #27: a self-contained app has no external integration
    # or background infrastructure; such steps would be NOT_VERIFIED, not passed.
    'The plan is run against the real app inside the build and every failing step is sent back for repair, so its test data must be valid under the product\'s own rules (dates from today within the allowed window, phone numbers in local format, unique values where duplicates are refused) and expect_text_contains must quote text the page really shows. Never write a fixed calendar date in a step: use ${today}, ${date_plus_N} or ${date_minus_N} (N days from the day the plan runs), which the platform fills in. '
    'When the approved spec stack is self-contained (embedded SQLite), omit the integration kind and any external-integration or background-job steps: they are out of scope and are reported as not verified. '
    'Each persona has an id/role and HTTP steps. Every step has id, kind, acceptance_ids referencing only acceptance IDs from the approved ProductSpec, method, path and expect_status; optional headers/json/expect_json_contains/expect_text_contains/capture may be used, except that a data_create or data_update step sent with POST, PUT or PATCH must carry a non-empty "json" body with every field the endpoint requires, valid under the approved rules (a write step without a body is refused before the app is tested). Use ${name} variables captured from earlier JSON responses so login/session and CRUD can be exercised end-to-end; "capture" maps a variable name to a path into the JSON response: "id", "data.id", "items[0].id", or "[0].id" when the response itself is a JSON array. Do not hard-code a showcase domain: derive paths and payloads from the generated product. '
    'Never write outside the repository and never include secrets. Generate automated tests, README/setup, accessible responsive UI when relevant, i18n scaffolding, safe integration adapters, CI/deployment metadata, and production-grade error handling. Avoid generic AI-template styling; create a coherent design system appropriate to the product. '
    + 'Never call alert(), confirm() or prompt() in the product (also not in a repair): the build is rejected for it; show '
    'every message inside the page, in a status element (role="status") or next to the field. '
    + GENERATION_CONSTRAINTS
    + CONTENT_ONLY_RULES
)
_GENERATOR_SYSTEM = _GENERATOR_BASE + guidance_for('generator')   # the whole prompt; skill_selection composes the per-build one
_REPAIR_BASE = (
    'You are Omni Repair Agent. Return only JSON: '
    '{"files":[{"path":"...","content":"... or null"}]}. '
    'Make the smallest safe patch that fixes supplied acceptance failures. '
    'Repository entries that include "content" are the full current file: edit from that content and '
    'return each changed file in full. '
    + MANIFEST_SHAPE +
    'Do not remove unrelated working behavior. '
    'Never special-case particular test values (names, dates, ids, phone numbers) in product code to make a check pass; '
    'fix the general behaviour. If an acceptance step itself uses data that is invalid under the approved rules '
    '(for example a past or fixed date), correct that step in .omni/project.json -- use ${today} or ${date_plus_N} '
    'for dates -- and keep the rule in the app. '
    'You must write actual tests. If you fail to use pytest/jest, the build '
    'will be rejected permanently. '
    + 'Never call alert(), confirm() or prompt() in the product (also not in a repair): the build is rejected for it; show '
    'every message inside the page, in a status element (role="status") or next to the field. '
    + GENERATION_CONSTRAINTS
    + CONTENT_ONLY_RULES
)
_REPAIR_SYSTEM = _REPAIR_BASE + guidance_for('repair')   # the whole prompt; skill_selection composes the per-build one

# M2 Revision 4 (native adaptation): repo_summary is already a lightweight
# {path, chars} listing (see AutonomousProductEngine._summary), never file
# content, but a large generated tree (a stray node_modules/, build output,
# a vendored binary) can still bloat that listing with entries that give the
# repair model nothing useful to act on. Filtered out before being sent, and
# capped, so the prompt stays focused on files the model can actually fix.
_NOISY_PATH_PREFIXES = ('node_modules/', '.git/', 'dist/', 'build/', '__pycache__/', '.venv/', 'venv/')
_NOISY_SUFFIXES = ('.png', '.jpg', '.jpeg', '.gif', '.ico', '.woff', '.woff2', '.zip', '.tar', '.gz', '.pdf', '.mp4', '.mp3')
_MAX_REPAIR_FILE_ENTRIES = 300

def _filter_repo_summary(repo_summary: dict) -> dict:
    files = repo_summary.get('files', [])
    kept = [
        f for f in files
        if not str(f.get('path', '')).startswith(_NOISY_PATH_PREFIXES)
        and not str(f.get('path', '')).lower().endswith(_NOISY_SUFFIXES)
    ][:_MAX_REPAIR_FILE_ENTRIES]
    return {
        'file_count': repo_summary.get('file_count'),
        'total_chars': repo_summary.get('total_chars'),
        'files': kept,
        'files_omitted_from_prompt': max(0, len(files) - len(kept)),
        **({'content_note': repo_summary['content_note']} if 'content_note' in repo_summary else {}),
        **({'base_repository_fingerprint': repo_summary['base_repository_fingerprint']}
           if 'base_repository_fingerprint' in repo_summary else {}),
        **({'candidate_files': repo_summary['candidate_files']}
           if 'candidate_files' in repo_summary else {}),
    }
_CHANGE_SYSTEM = (
    "Classify a user's follow-up against the approved spec. Return only JSON "
    "with category (system_bug|missing_requirement|change_request|ambiguous), "
    "reason, acceptance_ids. system_bug/missing_requirement must reference "
    "acceptance IDs already in the contract."
)

class ArchitectAgent:
    def __init__(self, gateway: OpenAICompatibleGateway, skills: SkillContext | None = None):
        self.gateway = gateway
        self.skills = skills if skills is not None else SkillContext(observing=False)   # no shared context: the old prompt
    def create_spec(self, prompt: str, *, deterministic_floor: dict | None = None) -> ProductSpec:
        if not prompt.strip():
            raise ValueError('prompt cannot be empty')
        self.skills.observe_prompt(prompt)
        system = self.skills.system('architect', _ARCHITECT_BASE, _ARCHITECT_SYSTEM)
        user = prompt
        if deterministic_floor is not None:
            user = json.dumps({
                'user_prompt': prompt,
                'deterministic_floor': deterministic_floor,
                'instruction': 'Enrich the product specification without removing or weakening any deterministic minimum.',
            }, ensure_ascii=False)
        data = self.gateway.complete_json(system=system, user=user, max_tokens=6000)
        try:
            return ProductSpec.from_dict(data)
        except (ValueError, TypeError, AttributeError) as first_error:
            # One corrective round with the validator's exact complaint; a
            # second invalid answer fails the build explicitly. Both calls are
            # ordinary recorded, budget-checked model calls.
            correction = json.dumps({
                'original_request': user,
                'invalid_specification': data,
                'validation_error': str(first_error)[:500],
                'instruction': 'Return the corrected specification as JSON with exactly the required shape and keys.',
            }, ensure_ascii=False, default=str)
            data = self.gateway.complete_json(system=system, user=correction, max_tokens=6000)
            try:
                return ProductSpec.from_dict(data)
            except (ValueError, TypeError, AttributeError) as second_error:
                raise ValueError(f'architect returned an invalid specification twice: {second_error} '
                                 f'(first: {first_error})') from second_error

def _code_shape_guard(data) -> None:
    """Reject an answer whose Python lost its indentation (founder builds bld_3f5dc453 / bld_5b2e8f58, 2026-11-09:
    Sonnet answers with every block flattened -- "expected an indented block" in all files -- were adopted and burned
    every repair round). Raised as a model-output rejection so the router escalates to the next model."""
    from .model_gateway import ModelJSONRejected
    files = data.get('files') if isinstance(data, dict) else None
    for item in files or []:
        if not isinstance(item, dict):
            continue
        path, content = str(item.get('path', '')), item.get('content')
        if not path.endswith('.py') or not isinstance(content, str):
            continue
        try:
            compile(content, path, 'exec')
        except IndentationError as exc:
            raise ModelJSONRejected(f'code lost its indentation: {path}:{exc.lineno} {exc.msg}', raw='',
                                    diagnostic={'reason': 'indentation_lost', 'path': path, 'line': exc.lineno})
        except (SyntaxError, ValueError):
            continue        # other syntax problems are the repair loop's job


def _guarded(gateway) -> dict:
    """validate= only for the routed gateway (it escalates); plain gateways keep their old call shape."""
    return {'validate': _code_shape_guard} if getattr(gateway, 'accepts_task_tag', False) else {}


class GeneratorAgent:
    def __init__(self, gateway: OpenAICompatibleGateway, skills: SkillContext | None = None):
        self.gateway = gateway
        self.skills = skills if skills is not None else SkillContext(observing=False)   # no shared context: the old prompt
        # The free page's own writer (site_content.full_page.install sets it, for that build only): an object with
        # writer_prompt() and selection(kind). None: the general generator's prompt, as for every other product.
        self.page_prompt = None
    def _system(self) -> str:
        if self.page_prompt is None:
            return self.skills.system('generator', _GENERATOR_BASE, _GENERATOR_SYSTEM)
        self.skills.record_page(self.page_prompt.selection(self.skills.kind))
        return self.page_prompt.writer_prompt()
    def generate(self, spec: ProductSpec) -> tuple:
        self.skills.observe_spec(spec)
        data = self.gateway.complete_json(
            system=self._system(),
            user=json.dumps(spec.to_dict(), ensure_ascii=False),
            # Rehearsal 37840698696: with the quality skills the code is longer
            # and 12k output tokens truncated the JSON on every model.
            max_tokens=40000,  # bld_624610bc (2026-11-09): a 51K-char app.py needs ~15K tokens alone
            **_guarded(self.gateway),
        )
        return parse_patch(data)

# Strict structured output is opt-in; legacy repair remains the default.
# Both routes reuse the existing TaskTaggedGateway and FinOps reservation.
_REPAIR_SYSTEM_V1 = (
    'Reply with a single JSON object: '
    '{"schema_version":1,"reason_code":"FIX_COMPILE_ERROR",'
    '"base_repository_fingerprint":"sha256:<64 lowercase hex>",'
    '"changes":[{"path":"src/app.py","operation":"UPSERT","content":"whole corrected file"}],'
    '"repaired_acceptance_ids":["A1"],"summary":"minimal repair",'
    '"requires_dependency_change":false}. '
    'Copy the current repository fingerprint exactly. '
    'Only edit files explicitly named in the reported compiler or test evidence. '
    'Never change tests, acceptance policy, secrets, manifests or lockfiles; '
    'never delete files, execute shell or broaden approved scope.'
    + REQUEST_FIDELITY_GUIDANCE
)


class RepairAgent:
    def __init__(self, gateway: OpenAICompatibleGateway, skills: SkillContext | None = None):
        self.gateway = gateway
        self.skills = skills if skills is not None else SkillContext(observing=False)   # no shared context: the old prompt
    def repair(self, *, spec: ProductSpec, repo_summary: dict, failures: list[dict]) -> tuple:
        structured = os.getenv('OMNI_REPAIR_STRUCTURED_V1') == '1'
        payload = {'spec': spec.to_dict(), 'repository': _filter_repo_summary(repo_summary), 'failures': failures}
        if not structured:
            self.skills.observe_spec(spec)
            data = self.gateway.complete_json(
                system=self.skills.system('repair', _REPAIR_BASE, _REPAIR_SYSTEM, failures), user=json.dumps(payload, ensure_ascii=False), max_tokens=32000,
                **_guarded(self.gateway))
            return parse_patch(data)
        from .repair_contracts import validated_file_patches, sanitized_tail
        from .repository_patch import PatchValidationError
        base_fp = repo_summary.get('base_repository_fingerprint')
        if not isinstance(base_fp, str) or not base_fp.startswith('sha256:'):
            raise PatchValidationError('repair requires the real repository fingerprint')
        payload['failures'] = [
            {'acceptance_id': str(f.get('acceptance_id', ''))[:100],
             'message': sanitized_tail(str(f.get('message', '')), limit=1200),
             'evidence': sanitized_tail(str(f.get('evidence', '')), limit=4000)}
            for f in failures[:20] if isinstance(f, dict)]
        candidates = repo_summary.get('candidate_files') or []
        if not candidates:
            raise PatchValidationError('repair target UNKNOWN; more diagnosis required')
        data = self.gateway.complete_json(
            system=_REPAIR_SYSTEM_V1, user=json.dumps(payload, ensure_ascii=False), max_tokens=12000)
        patches = validated_file_patches(
            data, base_fingerprint=base_fp, approved_acceptance_ids={a.id for a in spec.acceptance})
        allowed = {candidate['path'] for candidate in candidates}
        if not {p.path for p in patches}.issubset(allowed):
            raise PatchValidationError('repair changed a path without diagnostic evidence')
        return patches

class ChangeClassifierAgent:
    # a change to the owner's full page (site_content/change_allows.Scope): the same call also reads what may be taken away
    scope = None

    def __init__(self, gateway: OpenAICompatibleGateway):
        self.gateway = gateway
    def classify(self, *, spec: ProductSpec, followup: str) -> ChangeAssessment:
        payload = {'approved_spec': spec.to_dict(), 'followup': followup}
        system = _CHANGE_SYSTEM
        if self.scope is not None:
            from .site_content.change_allows import SYSTEM
            system, payload['site'] = system + SYSTEM, self.scope.inventory
        data = self.gateway.complete_json(
            system=system,
            user=json.dumps(payload, ensure_ascii=False),
            max_tokens=2000,
        )
        if self.scope is not None:
            self.scope.read(data.get('allows') if isinstance(data, dict) else None)
        return ChangeAssessment.from_dict(data, spec=spec)
