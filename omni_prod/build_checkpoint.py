"""S4.2 (plan v3): a build whose worker dies continues from its last checkpoint instead of starting over or failing.

The owner, 2026-11-26 10:13 UTC: option (א), continue -- and "את כל העניין של העלות אפשרית לשים בצד כרגע": no exposure or
liability accounting for the call that was in flight at the crash. What the ledger records is counted, nothing more.

Where a checkpoint lives
------------------------
build_jobs.evidence_json -> 'checkpoint' holds the LAST checkpoint of the build: a small, versioned record that names
everything else by durable key and sha256. Not a table, because the record has exactly the lifetime and the readers of
the build's evidence: one worker writes it, only while the build is RUNNING under that worker's recovery epoch
(write_record is fenced on status and recovery_attempts); the janitor decides on it in the same transaction that locks
the build_jobs row (maintenance.recover_lost_running); the worker reads it with the claim; and the terminal evidence
keeps it (CarryEvidence), so the build's record shows which checkpoint it reached. Nothing is migrated.

The bytes go to the build's object storage (the store the round snapshots already use), each object named by its own
content and checked by sha256 when it is read back:
  build-checkpoints/<build>/spec-<sha16>.json            the architect's spec (canonical JSON)
  build-checkpoints/<build>/written-<sha16>.json         a game's accepted answer, before its pictures (game_free/kept_answer.py)
  build-checkpoints/<build>/repo-e<epoch>-<sha16>.zip     the verified repository of the round
  build-checkpoints/<build>/state-<round>-<sha16>.json    the repair loop's state and the verification history

The record (version 1):
  stage            'spec' | 'code' | 'round' | 'finished'  (autonomous_core.RESUME_STAGES); 'code' names a snapshot and
                   no state, and is written only when a plan drives the build
                   (and always for a game, which no plan drives)
  round            repair rounds covered (0 = round 0); None for 'spec'
  spec             {key, sha256 of the bytes, fingerprint of the spec}
  written          {key, sha256} on a 'spec' record of a game with generated art, else absent
  snapshot, state  {key, sha256, ...} for 'round' and 'finished'
  contract_fingerprint, prompt_sha256   what the build was approved with and built from; a resume checks both
  paid_calls       the provider calls of the build that completed so far, as the attempt ledger records them
  resumable        False with `why_not` when the build cannot continue from it (later content-route rounds keep the
                   document in memory); a spec checkpoint is resumable because generation can be rerun from it
  epoch, worker, written_at (the database's clock)
  source_commit, code_sha256   the code that wrote it, by name (None = not known) and by its bytes: what its checks said is believed only by the same code (same_code)
"""
from __future__ import annotations

import functools
import hashlib
import json
import logging
import os
import re
from pathlib import Path
from dataclasses import dataclass, field
from decimal import Decimal

from .evidence_json import dumps_evidence

CHECKPOINT_VERSION = 1
KEY_PREFIX = 'build-checkpoints'
_HEX64 = re.compile(r'^[0-9a-f]{64}$')
_LOG = logging.getLogger(__name__)
# The calls of a build the record lists one by one (the count and the sum always cover all of them).
MAX_LISTED_CALLS = 60


class CheckpointUnusable(RuntimeError):
    """A recovered build that was requeued to continue cannot: its checkpoint is missing, of another version, does not
    belong to this build's approval or prompt, or its stored bytes do not match the sha256 it recorded. The build fails
    by name (checkpoint_unusable) -- it never starts over in silence, and never continues from bytes it cannot trust."""


def source_commit() -> str | None:
    """The commit this worker runs (OMNI_SOURCE_COMMIT, written by the deploy). None when it is not known."""
    value = (os.getenv('OMNI_SOURCE_COMMIT') or '').strip()
    return value if value and value != 'unknown' else None


@functools.lru_cache(maxsize=1)
def code_sha256() -> str:
    """The files this process really runs (every file of the package, by path and bytes). After a deploy that failed and was rolled back,
    OMNI_SOURCE_COMMIT can name the new commit while the old code is running: the bytes cannot."""
    root, out = Path(__file__).resolve().parent, hashlib.sha256()
    for p in sorted(p for p in root.rglob('*') if p.is_file() and '__pycache__' not in p.parts):
        out.update(p.relative_to(root).as_posix().encode('utf-8') + b'\0' + hashlib.sha256(p.read_bytes()).digest())
    return out.hexdigest()


def same_code(record: dict) -> bool:
    """The checkpoint was written by the very code that reads it. A deploy between the two may have changed a check, so the stored
    results are then not believed and the version is verified again. A commit that is not known, on either side, is not the same,
    and neither is a commit whose files are not the ones that wrote it (code_sha256)."""
    now = source_commit()
    return now is not None and record.get('source_commit') == now and record.get('code_sha256') == code_sha256()


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value) -> bytes:
    return json.dumps(json.loads(dumps_evidence(value)), sort_keys=True, ensure_ascii=False,
                      separators=(',', ':')).encode('utf-8')


def spec_fingerprint(spec) -> str:
    return sha256_hex(canonical(spec.to_dict()))


def prompt_sha256(prompt: str) -> str:
    return sha256_hex((prompt or '').encode('utf-8'))


# The engine's pictures are made inside create_spec, before the first checkpoint: a must picture that fails there leaves this record.
# Nothing is loaded from it. A build the customer approves to try again builds anew under the first build's picture keys, so what was
# bought (the art director's kept brief, every stored picture) is read and not paid again. A lost worker is never requeued on it.
PICTURES_STAGE = 'pictures'


def pictures_only(record) -> bool:
    return bool(isinstance(record, dict) and record.get('version') == CHECKPOINT_VERSION and record.get('stage') == PICTURES_STAGE
                and record.get('picture_build_id'))


def keeps_pictures(evidence) -> bool:
    """Whether trying this build again reads the pictures it bought: its own save point, or the one it was given."""
    evidence = evidence if isinstance(evidence, dict) else {}
    given = evidence.get('resume_from') if isinstance(evidence.get('resume_from'), dict) else {}
    return pictures_only(evidence.get('checkpoint')) or (not usable(evidence.get('checkpoint'))[0] and pictures_only(given.get('checkpoint')))


def label(record: dict) -> str:
    """How a checkpoint is named in the evidence: 'spec', 'round 2', 'finished after round 3'."""
    stage, rounds = record.get('stage'), record.get('round')
    return stage if stage in ('spec', 'code', PICTURES_STAGE) else (f'round {rounds}' if stage == 'round' else f'finished after round {rounds}')


def usable(record) -> tuple[bool, str]:
    """Whether a build can continue from this record, read from the record alone (the janitor decides on it before any
    byte is read; the worker then checks every byte against its sha256). Never raises: the reason is the answer."""
    if record is None:
        return False, 'no checkpoint was written'
    if not isinstance(record, dict):
        return False, f'the checkpoint is a {type(record).__name__}, not a record'
    if record.get('version') != CHECKPOINT_VERSION:
        return False, f"checkpoint version {record.get('version')!r} is not {CHECKPOINT_VERSION}"
    if record.get('resumable') is not True:
        return False, f"the checkpoint says the build cannot continue from it: {record.get('why_not') or 'no reason'}"
    from .autonomous_core import RESUME_STAGES
    stage = record.get('stage')
    if stage not in RESUME_STAGES:
        return False, f'unknown checkpoint stage {stage!r}'
    spec = record.get('spec') if isinstance(record.get('spec'), dict) else {}
    if not (spec.get('key') and _HEX64.match(str(spec.get('sha256', ''))) and
            _HEX64.match(str(spec.get('fingerprint', '')))):
        return False, 'the checkpoint names no stored spec with its sha256'
    if stage == 'code':
        snap = record.get('snapshot') if isinstance(record.get('snapshot'), dict) else {}
        if not snap.get('key') or not all(_HEX64.match(str(snap.get(f, ''))) for f in ('sha256', 'zip_sha256')):
            return False, 'the checkpoint names no stored snapshot with its sha256'
    elif stage != 'spec':
        rounds = record.get('round')
        if isinstance(rounds, bool) or not isinstance(rounds, int) or rounds < 0:
            return False, f'the checkpoint names no round ({rounds!r})'
        for part, fields in (('snapshot', ('sha256', 'zip_sha256')), ('state', ('sha256',)),
                             ('best_snapshot', ('sha256', 'zip_sha256'))):
            if part == 'best_snapshot' and record.get(part) is None:
                continue                    # the best version is the current one (#541: it may differ)
            ref = record.get(part) if isinstance(record.get(part), dict) else {}
            if not ref.get('key') or not all(_HEX64.match(str(ref.get(f, ''))) for f in fields):
                return False, f'the checkpoint names no stored {part} with its sha256'
    return True, ''


def can_continue(status, error_code) -> bool:
    """Whether a build that ended this way may be continued by a new approved build: it failed, or its owner stopped it (the owner 2026-12-23).
    A build a gate stopped for a person to look at (gate_escalation) was not stopped by its owner: continuing it would meet the same gate."""
    status = str(getattr(status, 'value', status) or '').lower()
    return status == 'failed' or (status == 'cancelled' and error_code == 'cancelled_by_user')


def continue_from(evidence, *, build_id: str, status, error_code) -> str | None:
    """The build id a customer's "try again" continues from, or None when there is nothing to continue: the build that wrote the save point
    this build's evidence carries, else the one it was given and never got to work on. A save point a worker refused to trust
    (checkpoint_unusable) is not offered again: the next build would stop on it too, so it starts from the beginning."""
    evidence = evidence if isinstance(evidence, dict) else {}
    if not can_continue(status, error_code) or error_code == 'checkpoint_unusable':
        return None
    if usable(evidence.get('checkpoint'))[0] or pictures_only(evidence.get('checkpoint')):
        return str(evidence.get('checkpoint_build_id') or build_id)
    given = evidence.get('resume_from') if isinstance(evidence.get('resume_from'), dict) else {}
    given_ok = usable(given.get('checkpoint'))[0] or pictures_only(given.get('checkpoint'))
    return str(given['build_id']) if given.get('build_id') and given_ok else None


def picture_build(resume_from, build_id: str) -> str:
    """The build whose id the pictures of `build_id` are kept, counted and capped under: its own, unless it continues another build. Then it is
    the FIRST build of the chain, which every checkpoint carries on (`picture_build_id`), so what that build bought is read and never bought
    again, and one cap holds for all the builds that continue each other."""
    given = resume_from if isinstance(resume_from, dict) else {}
    checkpoint = given.get('checkpoint') if isinstance(given.get('checkpoint'), dict) else {}
    return str(checkpoint.get('picture_build_id') or given.get('build_id') or build_id)


def picture_build_of(pool, build_id: str) -> str:
    """picture_build, read from the build's own row (a game's pictures are set up before the claim is read)."""
    if pool is None:
        return build_id
    with pool.connection() as conn:
        row = conn.execute("SELECT evidence_json->'resume_from' FROM build_jobs WHERE id = %s", (build_id,)).fetchone()
    return picture_build(row[0] if row else None, build_id)


def not_resumable_reason(engine) -> str:
    """'' when a build on this engine can continue from its checkpoints. Later content-route rounds cannot resume
    because their document lives in worker memory; the spec checkpoint remains safe because generation reruns from it."""
    from .site_content import on_route
    if on_route(engine):
        return 'the content route (site_content) keeps its content document in the worker\'s memory'
    return ''


class AskedVision:
    """The vision gateway of a run, recording every question it passes on: the subject and the sha256 of the exact image
    bytes sent (image_match._ask). The checkpoint keeps them next to the verdicts, so a continued build can tell the
    same image from another one with the same subject (re-review of 73ed4b7, S4)."""

    accepts_task_tag = False

    def __init__(self, gateway, asked: list):
        self._gateway, self.asked = gateway, asked

    def complete_json(self, **kwargs):
        images = kwargs.get('images') or ()
        self.asked.append({'subject': str(json.loads(kwargs.get('user') or '{}').get('customer_asked_to_see') or ''),
                           'sha256': sha256_hex(bytes(images[0])) if images else None})
        return self._gateway.complete_json(**kwargs)


class ReplayVision:
    """The image check of a build that continues (lens 11, generated_images.install). The lost worker asked the vision
    model about every generated image before any code; its checkpoint keeps each question (subject, sha256 of the bytes)
    with its verdict. A question with the same subject AND the same bytes gets that verdict back, with no vision call.
    Any other question -- another image under the same subject, or one the checkpoint never answered -- is asked of the
    real model (`fallback`), so the check fails closed; with no fallback it raises."""

    accepts_task_tag = False

    def __init__(self, verdicts, questions, fallback=None, asked: list | None = None):
        # the verdict rows image_match wrote after a real answer, in the order the questions were sent
        answered = [dict(v) for v in (verdicts or ()) if isinstance(v, dict) and str(v.get('subject') or '').strip()
                    and not v.get('named_by')]      # a picture the check named itself (no subject) asked no question
        questions = [dict(q) for q in (questions or ()) if isinstance(q, dict)]
        self.pairs = list(zip(questions, answered)) if len(questions) == len(answered) else []
        self.fallback, self.asked = fallback, asked if asked is not None else []
        self.replayed = self.asked_again = 0

    def complete_json(self, **kwargs):
        images = kwargs.get('images') or ()
        subject = str(json.loads(kwargs.get('user') or '{}').get('customer_asked_to_see') or '').strip()
        digest = sha256_hex(bytes(images[0])) if images else None
        self.asked.append({'subject': subject, 'sha256': digest})
        for i, (question, verdict) in enumerate(self.pairs):
            if (digest is not None and question.get('sha256') == digest and question.get('subject', '').strip() == subject
                    and verdict['subject'].strip() == subject and 'shows' in verdict):
                del self.pairs[i]
                self.replayed += 1
                return {'matches': verdict.get('status') == 'MATCH', 'shows': verdict.get('shows', ''),
                        'reason': verdict.get('reason', '')}
        if self.fallback is None:
            raise ValueError('the checkpoint holds no verdict for these image bytes and no model may be asked')
        self.asked_again += 1
        return self.fallback.complete_json(**kwargs)


def vision_for(engine, gateway, recorded: dict | None):
    """The vision gateway the image check of this run uses: a recording one on a first run, a replaying one (with the
    real gateway behind it) on a continued run. The questions it sends are kept on the engine for the checkpoints."""
    core = getattr(engine, 'core', engine)
    asked: list = []
    core.image_questions = asked
    if recorded is None:
        return AskedVision(gateway, asked)
    return ReplayVision(recorded.get('image_match'), recorded.get('image_questions'), fallback=gateway, asked=asked)


# ---------------------------------------------------------------------------------------------------------- database
def read_claim(pool, build_id: str) -> dict:
    """Read the claim epoch and either this build's crash-recovery data or its explicitly approved source checkpoint."""
    with pool.connection() as conn:
        row = conn.execute("SELECT recovery_attempts, evidence_json->'checkpoint', evidence_json->'recovery', "
                           "evidence_json->'resume_from' "
                           "FROM build_jobs WHERE id = %s", (build_id,)).fetchone()
    if row is None:
        raise KeyError(f'build {build_id} has no job row')
    manual = row[3] if isinstance(row[3], dict) else None
    recovery = row[2] if isinstance(row[2], dict) else {}
    # A worker of this continued build was lost after the build wrote a save point of its own: that one is the newest, not the one it was given.
    own = bool(row[0]) and recovery.get('decision') == 'resume' and usable(row[1])[0]
    if manual and not own:
        return {'epoch': int(row[0] or 0), 'checkpoint': manual.get('checkpoint'), 'picture_build_id': picture_build(manual, build_id),
                'checkpoint_build_id': manual.get('build_id'), 'recovery': {
                    'decision': 'resume', 'recovery_attempt': int(row[0] or 0), 'manual': True},
                # what THIS build's lost worker used of the writer's tools (write_used); never the source build's, inside its checkpoint
                'own_codegen_tools': (row[1] or {}).get('codegen_tools') or manual.get('codegen_tools')}
    return {'epoch': int(row[0] or 0), 'checkpoint': row[1], 'recovery': row[2], 'picture_build_id': picture_build(manual, build_id)}


def resume_record(claim: dict | None) -> dict | None:
    """Return a checkpoint only for this epoch's recovery or explicit-resume decision; otherwise start fresh.
    A resume decision whose checkpoint is not usable raises CheckpointUnusable."""
    recovery = (claim or {}).get('recovery')
    if not isinstance(recovery, dict) or recovery.get('decision') != 'resume':
        return None
    if recovery.get('manual') and pictures_only(claim.get('checkpoint')):
        return None                 # the pictures only: a new build from the start, under the first build's picture keys
    if recovery.get('recovery_attempt') != claim.get('epoch'):
        raise CheckpointUnusable(f"the recovery record is for recovery attempt {recovery.get('recovery_attempt')!r}; "
                                 f"the build is at attempt {claim.get('epoch')!r}")
    ok, why = usable(claim.get('checkpoint'))
    if not ok:
        raise CheckpointUnusable(f'the build was authorized to continue, but {why}')
    return claim['checkpoint']


def codegen_tools_of(claim: dict | None) -> dict | None:
    """The code writer's tool stage of this build's EARLIER worker (codegen_tools), whether the build continues or starts over:
    its money and time were spent either way. A build that goes on from ANOTHER build's checkpoint reads only what its own lost worker
    used, None when there was none."""
    claim = claim or {}
    manual = (claim.get('recovery') or {}).get('manual')
    said = claim.get('own_codegen_tools') if manual else (claim.get('checkpoint') or {}).get('codegen_tools')
    return dict(said) if isinstance(said, dict) else None


def write_record(pool, build_id: str, epoch: int, record: dict) -> dict | None:
    """Store the build's last checkpoint. Fenced: only while the build is RUNNING under this worker's recovery epoch, so
    a worker the janitor gave up on can never overwrite the checkpoint of the worker that continues. Returns the stored
    record (with the database's written_at), or None when this worker no longer owns the build."""
    with pool.connection() as conn:
        with conn.transaction():
            row = conn.execute(
                "UPDATE build_jobs SET evidence_json = jsonb_set(COALESCE(evidence_json, '{}'::jsonb), '{checkpoint}', "
                "%s::jsonb || jsonb_build_object('written_at', now()), true) "
                "WHERE id = %s AND status = 'running' AND recovery_attempts = %s "
                "RETURNING evidence_json->'checkpoint'",
                (dumps_evidence(record), build_id, int(epoch))).fetchone()
    return row[0] if row else None


def write_used(pool, build_id: str, epoch: int, used: dict) -> bool:
    """The writer's tool stage, when a new checkpoint could not be written: its limits belong to the build, so the next worker
    must read what was used even when it goes on from an older version. It is written inside the checkpoint the build ALREADY
    has; a build that continues another one and has no checkpoint of its own keeps it beside the one it was given
    (`resume_from`), where read_claim finds it. The same fence as write_record. False when nothing was written: neither is
    there (a build that paid a provider and has none ends, maintenance.recover_lost_running, and starts no new stage), or the
    build is no longer this worker's."""
    with pool.connection() as conn:
        with conn.transaction():
            return conn.execute(
                "UPDATE build_jobs SET evidence_json = jsonb_set(evidence_json, CASE WHEN jsonb_typeof(evidence_json->'checkpoint') "
                "= 'object' THEN '{checkpoint,codegen_tools}'::text[] ELSE '{resume_from,codegen_tools}'::text[] END, %s::jsonb, true) "
                "WHERE 'object' IN (jsonb_typeof(evidence_json->'checkpoint'), jsonb_typeof(evidence_json->'resume_from')) "
                "AND id = %s AND status = 'running' AND recovery_attempts = %s",
                (dumps_evidence(used), build_id, int(epoch))).rowcount == 1


def completed_paid_calls(pool, build_id: str) -> dict:
    """The provider calls of the build that completed with a cost so far, every worker's, as the ledger records them:
    a refused call (cost 0) is not paid, and the call that is in flight (outcome 'unknown') has not completed."""
    with pool.connection() as conn:
        rows = conn.execute(
            "SELECT attempt_id, trace_id, task_type, model, outcome, metered_cost_usd, authorized_cost_usd "
            "FROM task_attempts WHERE build_id = %s AND kind = 'provider_call' AND outcome <> 'unknown' "
            "AND (COALESCE(metered_cost_usd, 0) > 0 OR (metered_cost_usd IS NULL AND COALESCE(authorized_cost_usd, 0) > 0)) "
            "ORDER BY created_at, attempt_seq", (build_id,)).fetchall()
    calls = [{'attempt_id': r[0], 'trace_id': r[1], 'task_type': r[2], 'model': r[3], 'outcome': r[4],
              'metered_cost_usd': None if r[5] is None else str(r[5]),
              'authorized_cost_usd': None if r[6] is None else str(r[6])} for r in rows]
    metered = sum((Decimal(str(r[5])) for r in rows if r[5] is not None), Decimal('0'))
    return {'count': len(calls), 'metered_usd': str(metered), 'unmetered': sum(1 for r in rows if r[5] is None),
            'calls': calls[-MAX_LISTED_CALLS:]}


def recorded_spend(pool, build_id: str, *, worker: str | None) -> dict:
    """What the ledger records of the build's EARLIER workers (every trace but `worker`, this worker's own trace: its
    calls are already in its gateway's state): their provider calls, the metered cost of those calls, and the
    authorized amount of their calls that have no metered cost -- the call in flight at the crash. That amount is
    what the settlement adds for such a call (worker_tasks.computed_provider_cost, unknown_exposure_usd, the same
    rows as prior_worker_metered_cost), so the budget that is left must not include it either: otherwise a continued
    build could settle above its reservation (review of 1edee7b: reservation 1.00, settled 1.118852)."""
    columns = ("SELECT count(*) FILTER (WHERE (COALESCE(authorized_cost_usd, 0) > 0 OR COALESCE(metered_cost_usd, 0) > 0) "
               "AND COALESCE(selection_reason, '') NOT LIKE '%%continuation #%%'), "
               "COALESCE(sum(metered_cost_usd), 0), "
               "COALESCE(sum(authorized_cost_usd) FILTER (WHERE metered_cost_usd IS NULL AND outcome IN ('ok', 'unknown')), 0), "
               "count(*), count(*) FILTER (WHERE metered_cost_usd IS NULL AND outcome IN ('ok', 'unknown') "
               "AND COALESCE(authorized_cost_usd, 0) > 0) FROM task_attempts WHERE build_id = %s AND kind = 'provider_call'")
    with pool.connection() as conn:
        if worker is None:        # no trace of its own (nothing called yet): every row is an earlier worker's
            row = conn.execute(columns, (build_id,)).fetchone()
        else:
            row = conn.execute(columns + ' AND trace_id IS DISTINCT FROM %s', (build_id, worker)).fetchone()
    return {'external_calls': int(row[0] or 0), 'metered_usd': Decimal(str(row[1] or 0)),
            'unanswered_authorized_usd': Decimal(str(row[2] or 0)), 'calls': int(row[3] or 0),
            'unknown_calls': int(row[4] or 0)}


def resume_budget(gateway, pool, build_id: str, *, worker: str | None) -> dict:
    """ONE ledger snapshot (re-review of 73ed4b7, S1) for both numbers a continued build needs of its earlier workers:
    what the settlement adds for them (gateway.prior_metered, the shape of worker_tasks.prior_worker_metered_cost) and
    what comes off the budget (carry_budget). Two reads let a row change in between -- the lost worker, still alive,
    completing its unanswered call -- and the settlement could then exceed the reservation."""
    spend = recorded_spend(pool, build_id, worker=worker)
    gateway.prior_metered = ({'calls': spend['calls'], 'metered_usd': spend['metered_usd'],
                              'unknown_calls': spend['unknown_calls'],
                              'unknown_exposure_usd': spend['unanswered_authorized_usd']}
                             if spend['calls'] else None)
    return carry_budget(gateway, spend)


def carry_budget(gateway, spend: dict) -> dict:
    """The same model budget for a build that continues: the earlier workers' recorded calls and metered cost come off
    the build's call limit and its reserved budget (bind_budget set them for the whole build). The limits are lowered,
    never this worker's spend state: the settlement reads that state as THIS worker's spend and adds the earlier
    workers from the ledger (worker_tasks.prior_worker_metered_cost), so counting them in the state too would count
    them twice."""
    import dataclasses
    policy = getattr(gateway, 'policy', None)
    if policy is None:
        return {'carried': False, 'why': 'the gateway has no model-use policy'}
    calls, metered = int(spend['external_calls']), Decimal(str(spend['metered_usd']))
    unanswered = Decimal(str(spend.get('unanswered_authorized_usd') or 0))
    lowered = dataclasses.replace(
        policy, external_budget_usd=max(policy.external_budget_usd - metered - unanswered, Decimal('0')),
        max_external_calls_per_build=max(policy.max_external_calls_per_build - calls, 0))
    gateway.policy = lowered
    if hasattr(gateway, 'policy_version'):
        from .attempt_ledger import content_version
        gateway.policy_version = content_version('model-use', lowered.zero_cost_mode, lowered.allow_external_fallback,
                                                 str(lowered.external_budget_usd), lowered.max_external_calls_per_build)
    return {'carried': True, 'external_calls': calls, 'metered_usd': str(metered),
            'unanswered_authorized_usd': str(unanswered), 'budget_left_usd': str(lowered.external_budget_usd), 'calls_left': lowered.max_external_calls_per_build}


# ------------------------------------------------------------------------------------------- the verification history
# State an executor of the chain keeps across rounds. The review's history decides later rounds (how many review rounds
# still block, which new finding is downgraded, the quarantine of a probe), as does the design critic's one polish
# round; the other three are the per-round evidence. Read and written as attributes, so the gate code is unchanged.
_CARRIED = (
    ('omni_prod.product_review', 'ProductReviewExecutor', None,
     {'reviews': 'json', 'quarantined': 'json', 'gate_waste_rounds': 'json', 'gate_waste_usd': 'decimal',
      'gate_waste_calls': 'json', '_spend_at_review': 'spend', 'escalate': 'json'}),
    ('omni_prod.visual_qa', 'VisualQAExecutor', 'design_critic',
     {'reviews': 'json', 'polish_rounds_used': 'json', 'polish_before': 'json'}),
    ('omni_prod.visual_qa', 'VisualQAExecutor', None, {'visual_rounds': 'json'}),
    ('omni_prod.behavior_acceptance', 'BehaviorAcceptanceExecutor', None, {'history': 'json'}),
    ('omni_prod.consistency_gate', 'ConsistencyGateExecutor', None, {'consistency_rounds': 'json'}),
)


def _targets(engine):
    import importlib
    from .behavior_acceptance import find_in_chain
    chain = getattr(getattr(engine, 'core', engine), 'executor', None)
    for module, cls_name, via, fields in _CARRIED:
        cls = getattr(importlib.import_module(module), cls_name)
        found = find_in_chain(chain, cls)
        if found is not None and via is not None:
            found = getattr(found, via, None)
        yield f'{cls_name}.{via}' if via else cls_name, found, fields


def _dump(kind: str, value):
    if kind == 'decimal':
        return str(value)
    if kind == 'spend':
        return [[str(usd), int(calls)] for usd, calls in value]
    return json.loads(dumps_evidence(value))


def _load(kind: str, value):
    if kind == 'decimal':
        return Decimal(str(value))
    if kind == 'spend':
        return [(Decimal(str(usd)), int(calls)) for usd, calls in value]
    return value


def capture_executors(engine) -> dict:
    out = {}
    for name, target, fields in _targets(engine):
        if target is None:
            continue
        out[name] = {attr: _dump(kind, getattr(target, attr)) for attr, kind in fields.items() if hasattr(target, attr)}
    return out


def capture_round_evidence(engine, checksums) -> dict:
    """What the checks said about the versions this checkpoint holds (worker_tasks.RoundEvidence, by the version's own sha256). A build
    that continues after its loop ended runs no check again, and without this the release policy reads every required check of a
    version that passed them all as NOT_RUN: the worker died after the last check and the good product ended FAILED. Evidence that
    cannot be stored never costs the checkpoint itself: it is logged, and the resumed build says NOT_RUN as before."""
    rounds = getattr(getattr(engine, 'round_evidence', None), 'rounds', None)
    if not isinstance(rounds, dict):
        return {}
    try:
        return {sha: json.loads(dumps_evidence(rounds[sha])) for sha in checksums if sha in rounds}
    except Exception as exc:
        _LOG.warning('CHECKPOINT_ROUND_EVIDENCE_NOT_STORED %s: %s', type(exc).__name__, exc)
        return {}


def restore_round_evidence(engine, saved: dict) -> list[str]:
    """Put it back on the new worker's tracker, under the sha256 it was recorded for: a version with other bytes never reads it."""
    rounds = getattr(getattr(engine, 'round_evidence', None), 'rounds', None)
    if not isinstance(rounds, dict):
        return []
    for sha, kept in (saved or {}).items():
        rounds.setdefault(sha, kept)
    return sorted(saved or {})


def restore_executors(engine, saved: dict) -> list[str]:
    """Put the carried history back on the new worker's chain. Returns what could not be restored (named in the
    evidence and logged: a chain without that executor), never a silent drop."""
    missing = []
    targets = {name: (target, fields) for name, target, fields in _targets(engine)}
    for name, values in (saved or {}).items():
        target, fields = targets.get(name, (None, {}))
        if target is None:
            missing.append(name)
            continue
        for attr, value in values.items():
            setattr(target, attr, _load(fields.get(attr, 'json'), value))
    if missing:
        _LOG.warning('CHECKPOINT_HISTORY_NOT_RESTORED %s: the resumed chain has no such executor', ', '.join(missing))
    return missing


# ------------------------------------------------------------------------------------------------------- the writer
class CheckpointWriter:
    """The engine's checkpoint_hook in the worker. Each checkpoint: the bytes to object storage first, then the ledger
    flushed (so it holds every completed call), then the record into build_jobs.evidence_json (fenced). A checkpoint
    that cannot be written is logged and listed in `errors` (the terminal evidence carries it); the build goes on -- the
    previous checkpoint, if any, stays the one a recovery would use."""

    def __init__(self, *, pool, build_id: str, epoch: int, store, zip_repo, contract_fingerprint, prompt: str, engine,
                 round_snapshots: list, flush=None, worker: str | None = None, why_not: str = '',
                 picture_build_id: str | None = None):
        self.pool, self.build_id, self.epoch = pool, build_id, int(epoch)
        self.store, self.zip_repo, self.engine = store, zip_repo, engine
        self.contract_fingerprint = contract_fingerprint
        self.picture_build_id = picture_build_id or build_id
        self.prompt_sha256 = prompt_sha256(prompt)
        self.round_snapshots, self.flush, self.worker, self.why_not = round_snapshots, flush, worker, why_not
        self.last: dict | None = None
        self.errors: list[dict] = []
        self._spec: tuple[str, dict] | None = None
        self._repos: dict[str, dict] = {}

    def _put(self, key: str, data: bytes) -> None:
        try:
            self.store.put_bytes(key, data)
        except Exception:
            # an immutable store refuses a key it has; the same bytes under it are the same object
            existing = self.store.get_bytes(key)
            if sha256_hex(existing) != sha256_hex(data):
                raise

    def _spec_ref(self, spec) -> dict:
        fingerprint = spec_fingerprint(spec)
        if self._spec is None or self._spec[0] != fingerprint:
            data = canonical(spec.to_dict())
            digest = sha256_hex(data)
            key = f'{KEY_PREFIX}/{self.build_id}/spec-{digest[:16]}.json'
            self._put(key, data)
            self._spec = (fingerprint, {'key': key, 'sha256': digest, 'fingerprint': fingerprint})
        return dict(self._spec[1])

    def _snapshot_ref(self, repo: dict) -> dict:
        from .workspace import _checksum
        checksum = _checksum(repo)
        if checksum not in self._repos:
            data = self.zip_repo(repo)
            key = f'{KEY_PREFIX}/{self.build_id}/repo-e{self.epoch}-{checksum[:16]}.zip'
            self._put(key, data)
            self._repos[checksum] = {'key': key, 'sha256': checksum, 'zip_sha256': sha256_hex(data), 'files': len(repo)}
        return dict(self._repos[checksum])

    def record(self, stage: str, payload: dict) -> dict:
        if stage == PICTURES_STAGE:
            return {'version': CHECKPOINT_VERSION, 'stage': stage, 'round': None, 'epoch': self.epoch, 'worker': self.worker,
                    'contract_fingerprint': self.contract_fingerprint, 'picture_build_id': self.picture_build_id,
                    'resumable': False, 'why_not': 'only the pictures are kept: the build starts again and reads them'}
        loop = payload.get('loop')
        resumable = stage == 'spec' or not self.why_not
        record = {'version': CHECKPOINT_VERSION, 'stage': stage, 'round': None if loop is None else int(loop['rounds']),
                  'spec': self._spec_ref(payload['spec']), 'contract_fingerprint': self.contract_fingerprint,
                  'prompt_sha256': self.prompt_sha256, 'epoch': self.epoch, 'worker': self.worker,
                  'source_commit': source_commit(), 'code_sha256': code_sha256(),
                  'picture_build_id': self.picture_build_id,         # whose id the pictures are kept under, for the build that continues this one
                  'resumable': resumable, 'why_not': None if resumable else self.why_not}
        from .codegen_tools import evidence_of
        record.update(evidence_of(self.engine))      # OMNI_CODEGEN_TOOLS: what its stage used; no key when the flag is off
        verdicts = getattr(getattr(self.engine, 'core', self.engine), 'image_match', None)
        if isinstance(verdicts, list):      # the image check ran before the architect; a resume replays it (ReplayVision)
            record['image_match'] = json.loads(dumps_evidence(verdicts))
            record['image_questions'] = [dict(q) for q in getattr(getattr(self.engine, 'core', self.engine),
                                                                  'image_questions', None) or ()]
        if stage == 'spec' and payload.get('written') is not None:      # a game's accepted answer, before its pictures
            data = json.dumps(payload['written'], sort_keys=True).encode('utf-8')          # byte for byte: this is the game's code, not evidence
            digest = sha256_hex(data)
            key = f'{KEY_PREFIX}/{self.build_id}/written-{digest[:16]}.json'
            self._put(key, data)
            record['written'] = {'key': key, 'sha256': digest}
        if stage == 'code':
            record.update(snapshot=self._snapshot_ref(payload['repository']), draft=bool(payload.get('draft')))
        elif stage != 'spec':
            from .workspace import _checksum
            versions = [_checksum(r) for r in (payload['repository'], payload.get('best_repository')) if r is not None]
            state = {'loop': loop, 'executors': capture_executors(self.engine),
                     'round_evidence': capture_round_evidence(self.engine, versions),
                     'round_snapshots': [dict(e) for e in self.round_snapshots]}
            data = canonical(state)
            digest = sha256_hex(data)
            key = f"{KEY_PREFIX}/{self.build_id}/state-{int(loop['rounds']):02d}-{digest[:16]}.json"
            self._put(key, data)
            record.update(snapshot=self._snapshot_ref(payload['repository']), state={'key': key, 'sha256': digest},
                          report_passed=bool(loop['report']['passed']), stop_reason=loop.get('stop_reason'))
            if payload.get('best_repository') is not None:   # #541: the best version is not the current one
                record['best_snapshot'] = self._snapshot_ref(payload['best_repository'])
        if self.flush is not None:
            self.flush()                     # the ledger first: the record counts what the ledger holds
        record['paid_calls'] = completed_paid_calls(self.pool, self.build_id)
        return record

    def __call__(self, stage: str, payload: dict) -> None:
        rounds = (payload.get('loop') or {}).get('rounds')
        if stage == PICTURES_STAGE and self.last is not None:
            return                  # a save point a build can go on from is never replaced by this one
        if stage not in ('spec', PICTURES_STAGE) and self.why_not:
            # A record no build can continue from must not replace the one it can: the content route's rounds wrote over its spec, and a
            # build that could have gone on from the spec had nothing to go on from.
            _LOG.info('CHECKPOINT_KEPT build=%s stage=%s round=%s is not resumable: %s', self.build_id, stage, rounds, self.why_not)
            return
        try:
            stored = write_record(self.pool, self.build_id, self.epoch, self.record(stage, payload))
        except Exception as exc:
            self.errors.append({'stage': stage, 'round': rounds, 'error': f'{type(exc).__name__}: {exc}'[:300]})
            _LOG.warning('CHECKPOINT_NOT_WRITTEN build=%s stage=%s round=%s: %s', self.build_id, stage, rounds, exc)
            self._keep_used(stage, rounds)
            return
        if stored is None:
            self.errors.append({'stage': stage, 'round': rounds,
                                'error': 'the build is no longer running under this worker (epoch '
                                         f'{self.epoch}); the checkpoint was not written'})
            _LOG.warning('CHECKPOINT_FENCED build=%s stage=%s epoch=%s', self.build_id, stage, self.epoch)
            return
        self.last = stored

    def _keep_used(self, stage: str, rounds) -> None:
        """The checkpoint was not written (the object storage failed): what the writer's tools used is still written, into the
        checkpoint that stays. Nothing without OMNI_CODEGEN_TOOLS. A second failure is listed too and never raised."""
        from .codegen_tools import evidence_of
        used = evidence_of(self.engine).get('codegen_tools')
        if not used:
            return
        try:
            if write_used(self.pool, self.build_id, self.epoch, used):
                self.last = self.last and {**self.last, 'codegen_tools': used}
                return
            why = 'there is no checkpoint to write it into, or the build is no longer running under this worker'
        except Exception as exc:
            why = f'{type(exc).__name__}: {exc}'[:300]
        self.errors.append({'stage': stage, 'round': rounds, 'error': f'the use of the writer\'s tools was not written: {why}'})
        _LOG.error('CODEGEN_TOOLS_USE_NOT_WRITTEN build=%s stage=%s: %s', self.build_id, stage, why)


# ------------------------------------------------------------------------------------------------------- the loader
@dataclass(frozen=True)
class Loaded:
    resume: object              # autonomous_core.ResumePoint
    record: dict
    executors: dict
    round_snapshots: list
    round_evidence: dict = field(default_factory=dict)      # sha256 of a stored version -> what its checks said

    def resumed_from(self, **extra) -> dict:
        r = self.record
        return {'checkpoint': label(r), 'stage': r['stage'], 'round': r.get('round'),
                'rounds_spent': r.get('round') or 0,
                'repository_sha256': (r.get('snapshot') or {}).get('sha256'),
                'snapshot_key': (r.get('snapshot') or {}).get('key'),
                'state_sha256': (r.get('state') or {}).get('sha256'),
                'spec_sha256': r['spec']['sha256'], 'spec_fingerprint': r['spec']['fingerprint'],
                'written_at': r.get('written_at'), 'written_by_worker': r.get('worker'), 'written_in_epoch': r.get('epoch'),
                'source_commit': r.get('source_commit'), 'resumed_on_commit': source_commit(),
                **({'written_unusable': r['written_unusable']} if r.get('written_unusable') else {}),
                'paid_calls_at_checkpoint': (r.get('paid_calls') or {}).get('count'), **extra}


def _read(store, key: str, sha256: str, what: str) -> bytes:
    try:
        data = store.get_bytes(key)
    except Exception as exc:
        raise CheckpointUnusable(f'the stored {what} {key} could not be read: {type(exc).__name__}: {exc}') from exc
    actual = sha256_hex(data)
    if actual != sha256:
        raise CheckpointUnusable(f'the stored {what} {key} has sha256 {actual}, the checkpoint recorded {sha256}')
    return data


def check_prompt(record: dict, prompt: str) -> None:
    """The prompt this worker builds from must be the one the checkpoint was written from. It is final only after
    every install, right before the engine runs, so it is checked there; the bytes are checked earlier (load)."""
    if record.get('prompt_sha256') != prompt_sha256(prompt):
        raise CheckpointUnusable('the prompt this worker builds from is not the one the checkpoint was written from '
                                 f"(sha256 {prompt_sha256(prompt)[:16]} vs {str(record.get('prompt_sha256'))[:16]})")


def load(record: dict, *, store, unzip, contract_fingerprint, build_id: str, prompt: str | None = None) -> Loaded:
    """Read the checkpoint's bytes back and check each against the sha256 the checkpoint recorded: the spec (bytes and
    fingerprint), the repository archive (bytes, then the repository's own checksum after unzipping) and the loop
    state, every key under this build's own prefix. Anything that does not match raises CheckpointUnusable. The worker
    calls it before any paid call of the run; `prompt`, when given, is checked too (check_prompt)."""
    from .autonomous_core import ResumePoint
    from .product_spec import ProductSpec
    from .workspace import _checksum
    ok, why = usable(record)
    if not ok:
        raise CheckpointUnusable(why)
    if store is None or not callable(getattr(store, 'get_bytes', None)):
        raise CheckpointUnusable('this worker has no object storage to read the checkpoint from')
    if record.get('contract_fingerprint') != contract_fingerprint:
        raise CheckpointUnusable(f"the checkpoint is of build contract {record.get('contract_fingerprint')!r}; the "
                                 f'build is bound to {contract_fingerprint!r}')
    if prompt is not None:
        check_prompt(record, prompt)
    prefix = f'{KEY_PREFIX}/{build_id}/'
    for part in ('spec', 'snapshot', 'state', 'best_snapshot'):
        key = (record.get(part) or {}).get('key')
        parts = str(key).split('/') if key is not None else []
        if key is not None and (not str(key).startswith(prefix) or '\\' in str(key)
                                or any(p in ('', '.', '..') for p in parts)):
            raise CheckpointUnusable(f'the checkpoint names {part} {key!r}, which is not under {prefix}')
    spec_ref = record['spec']
    raw = _read(store, spec_ref['key'], spec_ref['sha256'], 'spec')
    try:
        spec = ProductSpec.from_dict(json.loads(raw.decode('utf-8')))
    except (ValueError, TypeError, KeyError) as exc:
        raise CheckpointUnusable(f'the stored spec does not parse: {exc}') from exc
    if spec_fingerprint(spec) != spec_ref['fingerprint']:
        raise CheckpointUnusable('the stored spec is not the spec the checkpoint fingerprinted')
    if record['stage'] == 'spec' and isinstance(record.get('written'), dict):
        ref = record['written']
        try:                                    # the plan was read and checked: a game's answer that cannot be is said, and the build goes on from the plan alone
            if not str(ref.get('key')).startswith(prefix) or any(p in ('', '.', '..') for p in str(ref.get('key')).split('/')):
                raise CheckpointUnusable(f"the checkpoint names written {ref.get('key')!r}, which is not under {prefix}")
            written = json.loads(_read(store, ref['key'], ref['sha256'], 'written answer').decode('utf-8'))
        except (CheckpointUnusable, ValueError, KeyError) as exc:
            _LOG.error('GAME_ANSWER_UNREADABLE %s: the game is written again from the plan', exc)
            return Loaded(ResumePoint('spec', spec), {**record, 'written_unusable': type(exc).__name__}, {}, [])
        return Loaded(ResumePoint('spec', spec, written=written), record, {}, [])
    if record['stage'] == 'spec':
        return Loaded(ResumePoint('spec', spec), record, {}, [])

    def repository(snap: dict, what: str) -> dict:
        archive = _read(store, snap['key'], snap['zip_sha256'], what)
        try:
            repo = unzip(archive)
        except Exception as exc:
            raise CheckpointUnusable(f"the stored {what} {snap['key']} does not unzip: {exc}") from exc
        if _checksum(repo) != snap['sha256']:
            raise CheckpointUnusable(f"the repository in {snap['key']} has checksum {_checksum(repo)}, the checkpoint "
                                     f"recorded {snap['sha256']}")
        return repo
    repo = repository(record['snapshot'], 'repository archive')
    if record['stage'] == 'code':
        return Loaded(ResumePoint('code', spec, 0, repo, draft=record.get('draft') is True), record, {}, [])
    state_ref = record['state']
    best = repository(record['best_snapshot'], 'best version archive') if record.get('best_snapshot') else None
    try:
        state = json.loads(_read(store, state_ref['key'], state_ref['sha256'], 'loop state').decode('utf-8'))
        resume = ResumePoint(record['stage'], spec, int(record['round']), repo, state['loop'], best)
    except CheckpointUnusable:
        raise
    except (ValueError, TypeError, KeyError) as exc:
        raise CheckpointUnusable(f'the stored loop state does not load: {exc}') from exc
    if int(state['loop']['rounds']) != int(record['round']):
        raise CheckpointUnusable(f"the loop state is of round {state['loop']['rounds']}, the record of {record['round']}")
    return Loaded(resume, record, dict(state.get('executors') or {}), list(state.get('round_snapshots') or ()),
                  dict(state.get('round_evidence') or {}))


class FencedBilling:
    """The subscriptions of one run, settling and releasing only in the run's recovery epoch (re-review of 73ed4b7):
    settle, release and release_failed get `epoch`, and subscription_store.fence_build refuses a stale one with
    StaleWorker. Every other call passes through unchanged."""

    def __init__(self, subscriptions, epoch: int):
        self._subscriptions, self.epoch = subscriptions, int(epoch)

    def __getattr__(self, name):
        attr = getattr(self._subscriptions, name)
        if name in ('settle', 'release', 'release_failed'):
            return lambda **kw: attr(**kw, epoch=self.epoch)
        return attr


# ---------------------------------------------------------------------------------------- the terminal evidence
_TERMINAL = ('ready', 'failed', 'cancelled')


class CarryEvidence:
    """Wraps the jobs repository of one run: the terminal transition's evidence gains the keys `carried()` returns
    (the recovery record and the last checkpoint), whichever path ended the build. Keys the run's own evidence already
    has are left as the run wrote them. Every other call passes through unchanged."""

    def __init__(self, jobs, carried):
        self._jobs = jobs
        self._carried = carried

    def __getattr__(self, name):
        return getattr(self._jobs, name)

    def transition(self, **kw):
        target = getattr(kw.get('target'), 'value', kw.get('target'))
        evidence = kw.get('evidence_json')
        if target in _TERMINAL and isinstance(evidence, dict):
            try:
                extra = {k: v for k, v in (self._carried() or {}).items() if v is not None and k not in evidence}
            except Exception:                          # evidence never blocks a terminal state
                _LOG.warning('carried evidence failed', exc_info=True)
                extra = {}
            if extra:
                kw = {**kw, 'evidence_json': {**evidence, **extra}}
        return self._jobs.transition(**kw)
