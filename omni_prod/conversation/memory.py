"""Structured project memory (Unified Conversation OS §3).

A read model over the durable tables -- nothing here is a second copy of the
truth, and chat history is only one of thirteen separate sections:

  1 conversation          intake_messages
  2 approved requirements brief fields the customer stated/answered (project_briefs)
  3 assumptions           brief fields chosen by 148AI (delegated/default), unapproved until the brief is approved
  4 architecture          execution_plans (latest plan for the latest brief)
  5 execution plan + deps execution_plans.plan.execution_graph
  6 agent/skill execution agent_runs + agent_tasks of the latest build
  7 builds + versions     build_jobs, project_versions
  8 verification          build_stage_results of the latest build
  9 cost                  credit_reservations of the project's builds
 10 open items            pending questions, contradictions, feasibility blockers
 11 modifications         modification_requests of the project (followup, status, reason), newest first
 12 failures              FAILED build_jobs of the project (code, redacted message, incident signature)
 13 brand                 style/color/font/logo/references of the brief revision the customer APPROVED for a build
                          (the project's latest USED build_approvals row -> project_briefs; or, with contract_id, the
                          approval of that build contract), never the latest draft

Sections 11-13 and `digest()` are M1 of docs/design/project-memory.md: derived, read-only, nothing written. A section
whose query fails is the string 'unavailable' on the page, and `digest()` names it in `missing` -- it never stands in
for "no rows".

Every section is scoped to one project the caller is authorized for (the API
resolves the project key first). Brief revisions are immutable, so an earlier
approved decision is never erased by a later change: `history` lists them.
"""
from __future__ import annotations

import hashlib
import json
import os
import re

from .. import discovery as d
from ..secret_redaction import redact

SCHEMA = 'project-memory/2'
BRAND_FIELDS = ('style', 'color', 'font', 'logo', 'references')
MEMORY_SECTIONS = ('modifications', 'failures', 'brand')     # the sections a digest is built from
MAX_MODIFICATIONS, MAX_FAILURES = 20, 5
_FOLLOWUP_CHARS, _REASON_CHARS = 500, 300


def _q(pool, sql, args):
    try:
        with pool.connection() as conn:
            return conn.execute(sql, args).fetchall()
    except Exception as exc:  # a missing table on an older database: say so, never fail the page
        return exc


def snapshot(pool, *, project_id: str, internal_key: str, store, briefs) -> dict:
    out: dict = {'schema': SCHEMA, 'project_id': project_id}
    msgs = store.messages_for(project_id, limit=50)
    out['conversation'] = [{'role': m['role'], 'content': m['content'], 'brief_revision': m['brief_revision'],
                            'intent': (m.get('interpretation') or {}).get('intent')} for m in msgs]
    row = briefs.latest(project_id)
    if row is not None:
        f = row.brief.fields
        out['approved_requirements'] = {k: v['value'] for k, v in f.items() if v.get('source') in ('message', 'answer')}
        out['assumptions'] = {k: v['value'] for k, v in f.items() if v.get('source') in ('delegated', 'default')}
        out['brief'] = {'revision': row.revision, 'fingerprint': row.fingerprint, 'complete': row.complete}
        out['open_items'] = {'questions': [q.id for q in d.pending(row.brief)], 'contradictions': d.contradictions(row.brief)}
        plan = store.plan_for(project_id, row.fingerprint)
        if plan:
            p = plan['plan']
            out['architecture'] = {'plan_id': plan['id'], 'status': p.get('status'), 'architecture': p.get('architecture'),
                                   'feasibility': p.get('feasibility'), 'capability_gaps': p.get('capability_gaps')}
            out['execution_plan'] = {'tasks': [{'id': t['task_id'], 'department': t['department'], 'agent': t['responsible_agent'],
                                                'depends_on': t['dependencies']} for t in p['execution_graph']['tasks']],
                                     'layers': p.get('layers')}
            out['open_items']['blockers'] = [g['item'] for g in p.get('capability_gaps') or []]
    hist = _q(pool, 'SELECT revision, complete, fingerprint, created_at FROM project_briefs WHERE project_id = %s ORDER BY revision',
              (project_id,))
    out['history'] = [{'revision': r[0], 'complete': r[1], 'fingerprint': r[2][:16], 'at': r[3].isoformat()}
                      for r in hist] if isinstance(hist, list) else 'unavailable'
    builds = _q(pool, 'SELECT id, status, phase, version_id, created_at FROM build_jobs WHERE project_id = %s '
                      'ORDER BY created_at DESC LIMIT 5', (internal_key,))
    out['builds'] = [{'build_id': r[0], 'status': r[1], 'phase': r[2], 'version_id': r[3], 'at': r[4].isoformat()}
                     for r in builds] if isinstance(builds, list) else 'unavailable'
    versions = _q(pool, 'SELECT id, parent_id, repository_sha256, created_at FROM project_versions WHERE project_id = %s '
                        'ORDER BY created_at DESC LIMIT 10', (internal_key,))
    out['versions'] = [{'version_id': r[0], 'parent': r[1], 'sha256': r[2][:16], 'at': r[3].isoformat()}
                       for r in versions] if isinstance(versions, list) else 'unavailable'
    latest = builds[0][0] if isinstance(builds, list) and builds else None
    if latest:
        tasks = _q(pool, 'SELECT t.agent_key, t.state, t.evidence ->> \'plan_task\' FROM agent_tasks t JOIN agent_runs r ON r.id = t.run_id '
                         "WHERE r.subject_kind = 'build' AND r.subject_id = %s AND r.outcome IS DISTINCT FROM 'superseded' "
                         'ORDER BY t.created_at', (latest,))
        out['agent_execution'] = [{'agent': r[0], 'state': r[1], 'plan_task': r[2]} for r in tasks] if isinstance(tasks, list) else 'unavailable'
        checks = _q(pool, 'SELECT check_key, status, required, decision FROM build_stage_results WHERE build_id = %s ORDER BY id',
                    (latest,))
        out['verification'] = [{'check': r[0], 'status': r[1], 'required': r[2], 'decision': r[3]}
                               for r in checks] if isinstance(checks, list) else 'unavailable'
    cost = _q(pool, 'SELECT r.build_id, r.credits_reserved, r.estimated_provider_cost_usd, r.settled_provider_cost_usd, r.status '
                    'FROM credit_reservations r WHERE r.project_id = %s ORDER BY r.created_at DESC LIMIT 5', (internal_key,))
    out['cost'] = [{'build_id': r[0], 'credits': r[1], 'reserved_usd': str(r[2]), 'settled_usd': None if r[3] is None else str(r[3]),
                    'status': r[4]} for r in cost] if isinstance(cost, list) else 'unavailable'
    out['conversation_cost_usd'] = str(store.conversation_cost(project_id))
    out['modifications'] = modifications(pool, internal_key)
    out['failures'] = failures(pool, internal_key)
    out['brand'] = approved_brand(pool, project_id)
    return out


def _clip(text, n: int) -> str:
    return redact(str(text or ''))[:n]


def modifications(pool, internal_key: str):
    """modification_requests is keyed by the INTERNAL key (investor_app.py: mods.create(project_id=key))."""
    rows = _q(pool, 'SELECT id, followup, classification, status, error_message, promoted_version_id, created_at '
                    'FROM modification_requests WHERE project_id = %s ORDER BY created_at DESC, id DESC LIMIT %s',
              (internal_key, MAX_MODIFICATIONS))
    if not isinstance(rows, list):
        return 'unavailable'
    return [{'modification_id': r[0], 'followup': _clip(r[1], _FOLLOWUP_CHARS), 'classification': r[2], 'status': r[3],
             'reason': _clip(r[4], _REASON_CHARS) if r[3] in ('REJECTED', 'FAILED') and r[4] else None,
             'promoted_version_id': r[5], 'at': r[6].isoformat()} for r in rows]


def failures(pool, internal_key: str):
    rows = _q(pool, "SELECT id, error_code, error_message, evidence_json -> 'build_incident' ->> 'signature', created_at "
                    "FROM build_jobs WHERE project_id = %s AND status = 'failed' ORDER BY created_at DESC, id DESC LIMIT %s",
              (internal_key, MAX_FAILURES))
    if not isinstance(rows, list):
        return 'unavailable'
    return [{'build_id': r[0], 'error_code': r[1], 'error_message': _clip(r[2], _REASON_CHARS), 'signature': r[3],
             'at': r[4].isoformat()} for r in rows]


_BRAND_SQL = ("SELECT b.revision, b.brief_json FROM build_approvals a "
              "JOIN project_briefs b ON b.id = a.brief_id AND b.project_id = a.project_id WHERE a.project_id = %s ")


def approved_brand(pool, project_id: str, *, contract_id: str | None = None):
    """Brand of the brief revision the customer approved for a build, never of the latest draft, which may hold
    unapproved edits. Keyed by the PUBLIC id (build_approvals.project_id). Without contract_id: the project's latest
    USED approval (M1, the memory page). With contract_id: the approval of THAT build contract (M2 enters a build or a
    change by its contract). None: no such approval yet. 'unavailable': the read failed, or the approved brief has no
    fields (an empty brand is never reported as a brand).

    The logo and attachments come from the brief's own assets (discovery.Brief.assets, logo_picker.active), never from
    the build prompt, which also carries the customer's free text."""
    if contract_id is None:
        rows = _q(pool, _BRAND_SQL + "AND a.status = 'USED' ORDER BY a.created_at DESC, a.id DESC LIMIT 1", (project_id,))
    else:
        rows = _q(pool, _BRAND_SQL + "AND a.build_contract_id = %s ORDER BY a.created_at DESC, a.id DESC LIMIT 1",
                  (project_id, contract_id))
    if not isinstance(rows, list):
        return 'unavailable'
    if not rows:
        return None
    revision, data = rows[0]
    try:
        brief = d.Brief.from_dict(data if isinstance(data, dict) else json.loads(data))
    except Exception:          # an approved brief that no longer parses is a miss, never an empty brand
        return 'unavailable'
    if not brief.fields:
        return 'unavailable'
    from ..logo_picker import active as _kit
    fields = {k: {'value': v.get('value'), 'source': v.get('source')} for k, v in brief.fields.items() if k in BRAND_FIELDS}
    logo = brief.assets.get('logo') or {}
    kit = _kit(brief) or {}
    attachments = ([logo['id']] if logo.get('id') else []) + [i['id'] for i in brief.assets.get('images') or () if i.get('id')]
    return {'brief_revision': int(revision), 'fields': fields,
            'logo_kit_sha256': [kit['kit_sha256']] if kit.get('kit_sha256') else [],
            'uploaded_logo_sha256': [logo['sha256']] if logo.get('sha256') else [],
            'attachments': sorted(set(attachments))}


def _one_line(value) -> str:
    """A digest line is one line: a value the customer typed can never start a line of its own (a fake
    '[accepted change] ...' inside a followup stays inside its own line)."""
    return ' '.join(str(value if value is not None else '').split())


def digest(snap: dict, *, max_chars: int = 4000) -> dict:
    """A deterministic, bounded text of what a later build or change must not forget, in priority order: accepted
    changes (they must survive a rebuild), rejected and failed changes (do not repeat them), the approved brand, the
    last failure. A line that does not fit is counted as cut, never dropped silently. A section that could not be read
    is named in `missing`, and contributes nothing -- the caller decides (fail closed), the digest never pretends."""
    if max_chars < 256:
        raise ValueError('max_chars too small')
    missing = [k for k in MEMORY_SECTIONS if snap.get(k) == 'unavailable' or k not in snap]
    mods = snap.get('modifications') if isinstance(snap.get('modifications'), list) else []
    fails = snap.get('failures') if isinstance(snap.get('failures'), list) else []
    brand = snap.get('brand') if isinstance(snap.get('brand'), dict) else None
    groups = [
        ('accepted', [f"[accepted change] {_one_line(m['followup'])}" for m in mods if m['status'] == 'ACCEPTED']),
        ('rejected', [f"[rejected change, do not repeat] {_one_line(m['followup'])}"
                      + (f" (reason: {_one_line(m['reason'])})" if m['reason'] else '')
                      for m in mods if m['status'] == 'REJECTED']),
        ('failed_change', [f"[failed change] {_one_line(m['followup'])}" + (f" (error: {_one_line(m['reason'])})" if m['reason'] else '')
                           for m in mods if m['status'] == 'FAILED']),
        ('brand', [f"[brand] {k}: {_one_line(brand['fields'][k]['value'])}" for k in BRAND_FIELDS
                   if brand and k in brand['fields'] and _one_line(brand['fields'][k]['value'])]),
        ('last_failure', [f"[last build failure] {_one_line(fails[0]['error_code'])}: {_one_line(fails[0]['error_message'])}"]
                         if fails else []),
    ]
    lines, sections, used = [], {}, 0
    for name, items in groups:
        kept = cut = 0
        for line in items:
            if used + len(line) + 1 > max_chars:
                cut += 1
                continue
            lines.append(line)
            used += len(line) + 1
            kept += 1
        sections[name] = {'included': kept, 'cut': cut}
    text = '\n'.join(lines)
    return {'text': text, 'sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(), 'chars': len(text),
            'sections': sections, 'missing': missing}


# ---------------------------------------------------------------------------------------------------------------------
# M2 (docs/design/project-memory.md section 4 and 6): the flag, the record in evidence, and fix_marks.
# ---------------------------------------------------------------------------------------------------------------------
MEMORY_MODES = ('off', 'record', 'inject')


def project_memory_mode(env=None) -> str:
    """OMNI_PROJECT_MEMORY = off | record | inject. Unset or empty is off; any other value raises (CLAUDE.md section 3).
    `inject` parses but, until M3/M4 are built, behaves exactly like `record`: nothing reaches a generator."""
    raw = (os.environ if env is None else env).get('OMNI_PROJECT_MEMORY', '')
    value = raw.strip().lower()
    if value == '':
        return 'off'
    if value not in MEMORY_MODES:
        raise ValueError(f'OMNI_PROJECT_MEMORY={raw!r} is not one of {"|".join(MEMORY_MODES)}')
    return value


def _is_owner(account_id) -> bool:
    from ..pricing import owner_account
    return owner_account(account_id)


def effective_project_memory_mode(account_id, env=None) -> str:
    """The mode for THIS account: the owner's account only (coordinator's decision on #836, as OMNI_OUTPUT_<TYPE>=owner:
    pricing.owner_account, hard-coded, no exemption list). Any other account is `off` (no read, no write). A wrong value
    still raises for every account (project_memory_mode)."""
    mode = project_memory_mode(env)
    return mode if mode != 'off' and _is_owner(account_id) else 'off'


def record_evidence(pool, *, internal_key: str, public_id: str | None, contract_id: str | None) -> dict:
    """What a build or a change stores under evidence_json['project_memory']: the sha256, the length, the per-section
    counts and the missing sections of the digest -- NEVER its text. The key pair must be the one on the request row:
    an unbound request (no public id, or no contract to read the approved brief from) reads nothing and says so in
    `missing`; a key is never guessed. Never raises: a failure is {'error': <class name>, 'missing': [...]}."""
    try:
        absent = [name for name, v in (('no_public_project', public_id), ('no_build_contract', contract_id)) if not v]
        if absent:
            text = ''
            return {'sha256': hashlib.sha256(text.encode('utf-8')).hexdigest(), 'chars': 0, 'sections': {},
                    'missing': absent}
        if pool is None:
            raise LookupError('no database pool')
        snap = {'modifications': modifications(pool, internal_key), 'failures': failures(pool, internal_key),
                'brand': approved_brand(pool, public_id, contract_id=contract_id)}
        out = digest(snap)
        return {'sha256': out['sha256'], 'chars': out['chars'], 'sections': out['sections'], 'missing': out['missing']}
    except Exception as exc:
        return {'error': type(exc).__name__, 'missing': list(MEMORY_SECTIONS)}


_FIX_SOURCE_SUFFIXES = ('.html', '.css', '.js', '.ts', '.tsx', '.jsx', '.md')      # preferred: the customer's own source
_FIX_DATA_SUFFIXES = ('.json',)                                                    # only after every source file
FIX_MARKS_MAX, FIX_MARK_MIN_CHARS, FIX_MARK_MAX_CHARS = 8, 16, 200
FIX_CRITERIA_MAX = 8                      # criteria texts kept with the marks, each cut at FIX_MARK_MAX_CHARS
_FIX_LOCKFILES = ('package-lock.json', 'yarn.lock', 'pnpm-lock.yaml')
_IMPORT_LINE = re.compile(r"^(@?import\b|export\b.*\bfrom\b|(const|let|var)\b.*=\s*require\()")
_COMMENT_LINE = re.compile(r'^(//|/\*|\*|<!--)')
_DATA_URL = re.compile(r'data:[a-z]+/[a-z0-9.+-]+[;,]', re.I)
_BASE64_RUN = re.compile(r'[A-Za-z0-9+/]{40,}={0,2}')


def _is_data_blob(text: str, raw: str) -> bool:
    """A real data URL (`data:<type>/<subtype>;` or `,`), or a whitespace-separated token that is nothing but a base64 run
    (40+ characters of A-Za-z0-9+/ and up to two `=`, case as the customer wrote it in `raw`; surrounding quotes and
    brackets are ignored). A token with `:`, `.`, `?`, `-` or `_` in it is a link or a name, never a blob; the word "data:" in
    prose or code is not a data URL."""
    if _DATA_URL.search(text):
        return True
    return any(_BASE64_RUN.fullmatch(t.strip('"\'`(),;')) for t in raw.split(' '))


def _fix_mark_candidate(text: str, raw: str) -> bool:
    """16..200 characters (a longer line is skipped, never cut), some letter or digit, and not a pure import, comment or
    data blob."""
    return (FIX_MARK_MIN_CHARS <= len(text) <= FIX_MARK_MAX_CHARS and any(c.isalnum() for c in text)
            and not _IMPORT_LINE.match(text) and not _COMMENT_LINE.match(text) and not _is_data_blob(text, raw))


def _fix_mark_tier(path: str) -> int | None:
    """0 source file, 1 json, None not a file whose lines are marks: not text, a lockfile, or minified."""
    base = path.lower().rsplit('/', 1)[-1]
    if base in _FIX_LOCKFILES or base.endswith('.lock') or '.min.' in base:
        return None
    if base.endswith(_FIX_SOURCE_SUFFIXES):
        return 0
    return 1 if base.endswith(_FIX_DATA_SUFFIXES) else None


def fix_marks(source: dict, candidate: dict) -> list[str]:
    """At most 8 lines a change ADDED, each 16..200 characters: present in the candidate and absent from the SAME file of
    the source (line-set difference per file), whitespace-collapsed and lower-cased, from text files only, and not a pure
    import, bracket/punctuation, comment or data (data: / base64) line. Lockfiles (package-lock.json, yarn.lock,
    pnpm-lock.yaml, *.lock) and minified files (`.min.` in the name) give none. Source files (.html .css .js .ts .tsx .jsx
    .md) fill the list first, .json only after them; within a group the files, in path order, take turns (round-robin) so one
    large file cannot fill every slot, each giving its longest line first, then by text: the same input gives the same list
    whatever the dict order. (Decision on #834, replacing the design's "longest first": a real probe
    stored a 540 KB line and dropped the real fix.) Pure; the text is customer code and goes only into the change's own
    evidence, whose size this bounds at 8 x 200 characters."""
    per_file: dict[int, dict[str, list[tuple[int, str]]]] = {0: {}, 1: {}}
    for path, content in candidate.items():
        tier = _fix_mark_tier(str(path))
        if tier is None or not isinstance(content, str):
            continue
        before = source.get(path)
        had = {' '.join(line.split()).lower() for line in before.splitlines()} if isinstance(before, str) else set()
        for line in content.splitlines():
            if len(line) > 20 * FIX_MARK_MAX_CHARS:        # a minified or generated line: do not even normalise it
                continue
            raw = ' '.join(line.split())
            text = raw.lower()
            if text in had or not _fix_mark_candidate(text, raw):
                continue
            # #836 re-review B2: redact the ORIGINAL case first (AIza..., AKIA..., eyJ... are case-sensitive), then lower-case
            stored = redact(raw).lower()
            per_file[tier].setdefault(str(path), []).append((-len(stored), stored))
    marks: list[str] = []
    for tier in (0, 1):
        files = [sorted(set(lines)) for _path, lines in sorted(per_file[tier].items())]     # path order; longest, then text
        for rank in range(max((len(f) for f in files), default=0)):                         # round-robin across the files
            for lines in files:
                if rank < len(lines) and lines[rank][1] not in marks and len(marks) < FIX_MARKS_MAX:
                    marks.append(lines[rank][1])
    return marks
