"""Replay deterministic gates over every stored real product version (read-only).

    python -m omni_prod.gate_replay

For each version in project_versions: load the repository from object storage
(checksum-verified), then
  * run the consistency gate and count blocking findings / advisories
    -- a blocking finding on a version that worked is a false positive and
       must be fixed before the gate is enabled;
  * measure what a repair prompt would contain (repo_summary): source files
    and characters with content vs. without, whether the entry point is in.
Prints one JSON summary line (no repository contents, no customer data).
"""
from __future__ import annotations

import json
import sys
from collections import Counter

from .consistency_gate import scan
from .modifier_engine import repo_summary


_CODE = ('.py', '.js', '.mjs', '.ts', '.tsx', '.jsx', '.html', '.css', '.sql', '.vue', '.svelte', '.json')
_NOT_CODE = ('.148ai/', 'rights/', 'docs/', 'node_modules/', 'dist/', 'build/')


def coverage(repo: dict[str, str]) -> dict:
    """Code a repair prompt shows in full. Rights/provenance metadata and docs
    are excluded from the prompt on purpose and are not counted as code."""
    summary = repo_summary(repo)
    src = [f for f in summary['files'] if f['path'].lower().endswith(_CODE) and not f['path'].startswith(_NOT_CODE)
           and f['path'] not in ('package-lock.json',)]
    with_content = [f for f in src if 'content' in f]
    entry = [p for p in repo if '/' not in p and p in ('app.py', 'main.py', 'server.py', 'index.js', 'server.js', 'app.js')]
    return {
        'source_files': len(src), 'source_files_with_content': len(with_content),
        'source_chars': sum(f['chars'] for f in src), 'source_chars_with_content': sum(f['chars'] for f in with_content),
        'largest_file_chars': max((f['chars'] for f in src), default=0),
        'entry_present': bool(entry), 'entry_in_prompt': all(any(f['path'] == e and 'content' in f for f in src) for e in entry),
        'omitted': sorted(f['path'] for f in src if 'content' not in f)[:8],
    }


def _fake_verify_commands(repo: dict[str, str]) -> list[str]:
    from .sandbox_executor import _is_fake_verification
    try:
        data = json.loads(repo.get('.omni/project.json') or '{}')
    except json.JSONDecodeError:
        return []
    out = []
    for item in data.get('verify') or []:
        argv = item.get('argv') if isinstance(item, dict) else None
        if isinstance(argv, list) and _is_fake_verification(tuple(argv)):
            out.append(' '.join(map(str, argv))[:120])
    return out


def replay(rows, load) -> dict:
    out = {'versions': 0, 'load_failures': 0, 'blocking_versions': 0, 'blocking_by_check': Counter(),
           'advisories_by_check': Counter(), 'examples': [], 'coverage': {'versions': 0, 'entry_in_prompt': 0,
           'all_source_in_prompt': 0, 'source_chars': 0, 'source_chars_with_content': 0, 'max_file_chars': 0,
           'omitted_examples': []}}
    for vid, key in rows:
        try:
            repo = load(key)
        except Exception as exc:
            out['load_failures'] += 1
            out['examples'].append({'version': vid, 'load_error': type(exc).__name__})
            continue
        out['versions'] += 1
        report = scan(repo)
        fake = _fake_verify_commands(repo)
        if fake:
            out['fake_verify_versions'] = out.get('fake_verify_versions', 0) + 1
            if len(out['examples']) < 12:
                out['examples'].append({'version': vid, 'fake_verify': fake[:3]})
        if report.blocking:
            out['blocking_versions'] += 1
            if len(out['examples']) < 12:
                out['examples'].append({'version': vid, 'blocking': [f'{f.check} {f.where()}: {f.message}' for f in report.blocking][:4]})
        out['blocking_by_check'].update(f.check for f in report.blocking)
        out['advisories_by_check'].update(f.check for f in report.advisories)
        c = coverage(repo)
        cov = out['coverage']
        cov['versions'] += 1
        cov['entry_in_prompt'] += int(c['entry_in_prompt'])
        cov['all_source_in_prompt'] += int(c['source_files'] == c['source_files_with_content'])
        cov['source_chars'] += c['source_chars']
        cov['source_chars_with_content'] += c['source_chars_with_content']
        cov['max_file_chars'] = max(cov['max_file_chars'], c['largest_file_chars'])
        if c['omitted'] and len(cov['omitted_examples']) < 8:
            cov['omitted_examples'].append({'version': vid, 'omitted': c['omitted']})
    out['blocking_by_check'] = dict(out['blocking_by_check'])
    out['advisories_by_check'] = dict(out['advisories_by_check'])
    return out


# 2026-12-20 (post-deploy verify-replay red since run 48073010801, 2026-12-08): the replay used to take the 10 newest stored
# versions whatever happened to their build. Most of them are drafts of builds that FAILED, so once the two old PASS
# versions left the window every run was red, and on 12-07 the one PASS had come from a draft that failed at build time.
# Only a version that a build finished READY is replayed (the INNER JOIN LATERAL: no READY build, no row). The columns after
# the artifact are what the build knew: its contract's output_family (how worker_tasks.game_engine_for decides a game), the
# account and the request (the free game's limits and brief checks), and the version's creation time (the stage's freshness
# rule, scripts/verify_replay_verdict.py). The build row is chosen deterministically (latest finish, then id).
# Known and NOT replayed: a version made by a promoted modification has no build_jobs row of its own.
_READY_VERSIONS_SQL = (
    'SELECT v.id, v.project_id, v.artifact_key, rb.family, rb.user_id, rb.prompt, v.created_at '
    'FROM project_versions v JOIN project_version_specs s ON s.version_id = v.id '
    "JOIN LATERAL (SELECT bc.contract_json->>'output_family' AS family, br.user_id, br.prompt "
    'FROM build_jobs b LEFT JOIN build_requests br ON br.build_id = b.id '
    'LEFT JOIN m5_build_contracts bc ON bc.id = br.build_contract_id '
    "WHERE b.result_version_id = v.id AND b.status = 'ready' "
    'ORDER BY b.finished_at DESC NULLS LAST, b.id DESC LIMIT 1) rb ON TRUE '
    'ORDER BY v.created_at DESC LIMIT %s')


def game_stage_for(repo: dict[str, str], *, user_id=None, request: str = ''):
    """The game_probe stage factory the build used for this repository, as `_verification_executor(game_stage=...)` takes it:
    a callable that takes the preview stage and returns the stage. The free-form builder's repository carries game.js and
    .omni/design.json (game_free.builder), the four-kind builder's carries game.json (game_kit.builder.DEFINITION_FILE).
    A game that is neither RAISES: a replay that judged it as a site would fail it for a plan it never had (the report
    then says why), never pass it.

    The free-form stage gets the state its build had (game_free.builder.free_game_engine): `owner` from the build's account
    (pricing.owner_account, so the owner's 120,000-character ceiling applies: a 64,058-character game that was READY must not
    fail the replay at 60,000) and the stored request (the brief's own words are checked against what the page shows)."""
    from .game_free.builder import CODE_FILE, NOTES_FILE, FreeProbeExecutor
    from .game_kit.builder import DEFINITION_FILE, GameProbeExecutor
    from .remote_sandbox import remote_executor_from_env
    if CODE_FILE in repo and NOTES_FILE in repo:
        from .game_free.builder import FreeState
        from .pricing import owner_account
        stage = FreeProbeExecutor(None, remote_executor_from_env())
        stage.state = FreeState(build_id='replay', owner=owner_account(user_id))
        stage.state.request = (request or '').strip()
        stage.recorded_kit = True          # the kit changes between releases: a stored game is held to the kit ITS build recorded, and is played as stored
        stage.as_built = True          # the flag of phone play may have changed since the version was delivered
        return stage.attach
    if DEFINITION_FILE in repo:
        return GameProbeExecutor(None, remote_executor_from_env()).attach
    raise ValueError(f'a game version with neither {CODE_FILE} + {NOTES_FILE} nor {DEFINITION_FILE}: its game_probe stage cannot be rebuilt')


def verify_versions(limit: int, deadline_s: float = 2400) -> dict:
    """Run the production verification chain (no model review: free) over the
    newest `limit` stored versions that have a spec AND that a build finished
    READY. Read-only for product data: the sandbox has no network and
    behavioural acceptance runs on a scratch data directory. With no READY
    version the report says `no_ready_versions` (scripts/verify_replay_verdict.py
    fails the stage naming that cause); it never passes."""
    import time
    from .behavior_acceptance import BehaviorAcceptanceExecutor, find_in_chain
    from .investor_app import _v28, _v28_pool, _verification_executor
    from .spec_repository import PostgresSpecRepository
    from .worker_tasks import contract_scope_for_version
    ws = _v28.engine.workspace
    specs = PostgresSpecRepository(_v28_pool)
    with _v28_pool.connection() as conn:
        rows = conn.execute(_READY_VERSIONS_SQL, (limit,)).fetchall()
    started, results = time.monotonic(), []
    for vid, pid, key, family, user_id, request, _created in rows:
        if time.monotonic() - started > deadline_s:
            results.append({'version': vid, 'status': 'NOT_RUN', 'why': 'deadline'})
            continue
        try:
            repo = ws._unzip_repo(ws.storage.get_bytes(key, verify=True))
            spec = specs.get(vid, pid)
            # A new chain for every version: a scope set for one version must never reach the next one, which may have
            # no contract (strict floor). This call site is run by tests/test_replay_scope_matches_production.py
            # (VerifyVersionsTests) and mutated by replay_content_scope NC4-NC7 (NC7 is the line below) and by
            # replay_ready_versions NC3/NC4 (the game_stage). A game gets its game_stage as at build time
            # (worker_tasks.game_engine_for): without it the chain is a site's and a game that was READY through game_probe
            # fails "the product has no behavioural acceptance plan".
            chain = _verification_executor(None, game_stage=game_stage_for(repo, user_id=user_id, request=request) if family == 'game' else None)
            _replay_screenshots(chain, vid)
            apply_version_scope(find_in_chain(chain, BehaviorAcceptanceExecutor),
                                contract_scope_for_version(_v28_pool, project_id=pid, version_id=vid))
            t0 = time.monotonic()
            report = chain.execute(repository=repo, spec=spec)
            policy = _policy_decision(vid, chain, spec, repo, report)
            visual = _visual_summary(chain)
            results.append({'version': vid, 'status': 'PASS' if report.passed else 'FAIL',
                             'seconds': round(time.monotonic() - t0), 'policy': policy['decision'],
                             'policy_blocking': policy['blocking'][:4], 'stage_rows': policy.get('stage_rows'),
                             'visual': visual,
                             'failing': [f'{f.acceptance_id}: {f.message}'[:200] for f in report.failures][:3]})
        except Exception as exc:
            results.append({'version': vid, 'status': 'ERROR', 'why': f'{type(exc).__name__}: {str(exc)[:200]}'})
    counts = Counter(r['status'] for r in results)
    policy = Counter(r.get('policy') for r in results if r.get('policy'))
    agree = sum(1 for r in results if r.get('policy') and (r['policy'] == 'READY') == (r['status'] == 'PASS'))
    return {'versions': len(results), 'no_ready_versions': not rows,
            'newest_ready_at': rows[0][6].isoformat() if rows and hasattr(rows[0][6], 'isoformat') else (str(rows[0][6]) if rows else None), 'counts': dict(counts), 'policy': dict(policy),
            'policy_agrees_with_chain': agree, 'float_overlap': float_overlap_summary(results), 'results': results}


def float_overlap_summary(results) -> dict:
    """The promotion evidence of the advisory rule visual_qa.float_overlap (FLOAT_PROMOTION): over the replayed versions,
    how many were scanned completely, how many carry a finding (each of those is a false positive when the version
    worked), and how many were NOT scanned completely. A version whose visual check did not run at all (an ERROR, a
    NOT_RUN, a chain that failed before the visual stage: no viewports) is incomplete, never skipped: nothing was
    scanned, so it proves nothing. Promotion needs flagged 0 and incomplete 0. `replayed` is every replayed version;
    a version is `flagged` when any viewport counts a finding, whether or not its scan finished; `skipped_pages` is the
    sum of the pages the scans named as not scanned (an HTTP error, the time budget)."""
    scanned = flagged = incomplete = skipped = 0
    for r in results:
        views = (r.get('visual') or {}).get('viewports') or {}
        scans = [e.get('float_scan') for e in views.values()]      # _visual_summary: the scan's status
        if views and all(x == 'OK' for x in scans):
            scanned += 1
        else:
            incomplete += 1
        skipped += sum(int(e.get('float_skipped') or 0) for e in views.values())
        if any((e.get('counts') or {}).get('float_overlap') for e in views.values()):
            flagged += 1
    return {'replayed': len(results), 'scanned': scanned, 'flagged': flagged, 'incomplete': incomplete,
            'skipped_pages': skipped}


def apply_version_scope(target, scope: dict | None) -> None:
    """Hand a stored version's contract scope to the behavioural acceptance exactly as the production change path
    does (worker_tasks.execute_modification: target.scope = contract_scope_for_version(...)).

    2026-11-25 (verify-replay 0/10, run 45607249874): this used to copy only the keys
    infrastructure/required_integrations/user_roles/defaults_applied/prompt, but contract_scope_for_version names the
    defaults 'defaults'. The 'static_content_site' default was dropped, so every content site that production had
    passed (v_089840b5472d4323, bld_c35b8332 READY) replayed as "missing required behavior kinds: data_create".
    """
    if target is not None and scope:
        target.scope = dict(scope)


def _replay_screenshots(chain, vid: str) -> None:
    """Replay: screenshots go to OMNI_REPLAY_OUT (a mounted folder the workflow
    uploads as an artifact) -- synthetic/stored products only, no third party."""
    import os
    from .behavior_acceptance import find_in_chain
    from .visual_qa import VisualQAExecutor
    out = os.getenv('OMNI_REPLAY_OUT', '').strip()
    target = find_in_chain(chain, VisualQAExecutor)
    if not out or target is None:
        return

    def sink(viewport: str, jpeg: bytes) -> str:
        path = os.path.join(out, f'{vid}-{viewport}.jpg')
        with open(path, 'wb') as f:
            f.write(jpeg)
        return os.path.basename(path)
    target.screenshot_sink = sink


def _visual_summary(chain) -> dict | None:
    from .behavior_acceptance import find_in_chain
    from .visual_qa import VisualQAExecutor
    target = find_in_chain(chain, VisualQAExecutor)
    v = getattr(target, 'last_visual', None) if target is not None else None
    if not v:
        return None
    return {'status': v.get('status'), 'viewports': {k: {'status': e.get('status'), 'counts': e.get('counts'),
                                                       'shot': e.get('screenshot_key'), 'reason': e.get('reason'),
                                                       'float_scan': (e.get('float_scan') or {}).get('status'),
                                                       'float_skipped': len((e.get('float_scan') or {}).get('skipped') or []),
                                                       'examples': [f"{f['kind']} {f.get('at', '')} {f.get('detail', '')}"[:120]
                                                                    for f in (e.get('findings') or [])[:6]]}
                                                   for k, e in (v.get('viewports') or {}).items()}}


def _policy_decision(vid, chain, spec, repo, report) -> dict:
    """Release-policy decision for a replayed version (no model review ran:
    the review check is advisory NOT_RUN; rights treated as clear)."""
    from types import SimpleNamespace
    from .quality_gate import assess_repository
    from .security_testing import hostile_repository_scan
    from .worker_tasks import release_quality_report
    result = SimpleNamespace(status='ready' if report.passed else 'failed', spec=spec, repository=repo, report=report)
    quality = assess_repository(spec=spec, repository=repo)
    security = hostile_repository_scan(repo)
    qr = release_quality_report(f'replay:{vid}', SimpleNamespace(executor=chain), None, result, quality, security,
                                SimpleNamespace(publish_allowed=True))
    if qr is None:
        return {'decision': 'ERROR', 'blocking': ['policy report could not be built']}
    stored = 0
    try:  # durable stage rows for the replay (migration 035), job_kind 'replay'
        from .investor_app import _v28_pool
        from .release_policy import persist
        stored = persist(_v28_pool, qr, job_kind='replay') if _v28_pool is not None else 0
    except Exception as exc:
        stored = f'{type(exc).__name__}'
    d = qr.to_dict()
    return {'decision': d['decision'], 'blocking': d['blocking'], 'stage_rows': stored}


def main() -> int:
    if len(sys.argv) > 2 and sys.argv[1] == '--verify':
        print('VERIFY_REPLAY ' + json.dumps(verify_versions(int(sys.argv[2])), ensure_ascii=False, default=str))
        return 0
    from .investor_app import _v28, _v28_pool
    ws = _v28.engine.workspace
    store = ws.storage
    with _v28_pool.connection() as conn:
        rows = conn.execute('SELECT id, artifact_key FROM project_versions ORDER BY created_at').fetchall()
    result = replay(rows, lambda key: ws._unzip_repo(store.get_bytes(key, verify=True)))
    print('GATE_REPLAY ' + json.dumps(result, ensure_ascii=False, default=str))
    return 0


if __name__ == '__main__':
    sys.exit(main())
