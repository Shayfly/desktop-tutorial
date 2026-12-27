"""Stop a running build between steps, and tell the owner what it is doing.

Directive 2026-10-09 §10 (cancel, task states) and §12 (the user always sees
progress). The worker never kills a model call or a sandbox run half way:
`checkpoint()` runs before every model call and before every sandbox run, so
a stop takes effect at the next step boundary and nothing is left
half-written. What was really spent until then is settled; the rest of the
reservation is released by the normal settlement path.

The live log is short customer-language sentences (no code, no prompts, no
secrets). Writing it is best effort: a log failure never changes a build.
"""
from __future__ import annotations

import logging
import threading
import time

_log = logging.getLogger(__name__)


class BuildCancelled(Exception):
    """The owner asked to stop this build; raised at a step boundary."""


class BuildDeadline(Exception):
    """The build ran past its own time limit; raised at a step boundary, before the queue would kill the worker with
    nothing written. It is not a cancel: the build FAILS (build_timeout), is settled, and the customer is told."""
    error_code = 'build_timeout'


class GateEscalation(BuildCancelled):
    """A probe was quarantined again after an earlier build quarantined it (Michael 2026-11-10 condition 5): the
    gate is broken, so the build stops for a human instead of counting three rounds again. Settles like a cancel."""


TASK_LABELS = {
    'architecture': 'מתכנן את מבנה המוצר והבדיקות',
    'codegen': 'כותב את הקוד',
    'repair': 'מתקן את מה שנכשל בבדיקות',
    'review': 'בודק איכות (QA) את הקוד',
    'classification': 'מסווג את בקשת השינוי',
    'modification': 'כותב את השינוי',
}


# game_free/picture_returns.py: a repair call AFTER the game passed every check. "Fixing what failed" would be false there, and a stop costs a
# finished game. The screen shows the line in the customer's language (assets/app.js logGameReturn; the texts are equal by test).
GAME_RETURN_LINES = {
    'he': 'המשחק כבר עבר את כל הבדיקות. עכשיו משפרים משהו שנראה לא נכון בתמונות שלו. עצירה עכשיו מוותרת על המשחק שכבר מוכן.',
    'en': 'The game already passed every check. We are now improving something that looks wrong in its pictures. Stopping now gives up the finished game.',
    'ar': 'اجتازت اللعبة كل الفحوصات بالفعل. نحسّن الآن شيئًا يبدو غير صحيح في صورها. الإيقاف الآن يعني التخلي عن اللعبة الجاهزة.',
}


class BuildControl:
    def __init__(self, jobs, build_id: str, *, repair_until_seconds: int | None = None,
                 stop_at_seconds: int | None = None, progress_window_seconds: int | None = None, clock=time.monotonic):
        from .queueing import BUILD_REPAIR_UNTIL_SECONDS, BUILD_STOP_AT_SECONDS
        self._jobs = jobs
        self.build_id = build_id
        self.repair_until_seconds = BUILD_REPAIR_UNTIL_SECONDS if repair_until_seconds is None else repair_until_seconds
        self.stop_at_seconds = BUILD_STOP_AT_SECONDS if stop_at_seconds is None else stop_at_seconds
        for name in ('repair_until_seconds', 'stop_at_seconds'):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise ValueError(f'{name} must be a positive number of seconds, got {value!r}')
        if self.repair_until_seconds >= self.stop_at_seconds:
            raise ValueError('repair_until_seconds must be below stop_at_seconds')
        # The owner 2026-12-12 (queueing.OWNER_BUILD_*): None (every build but his staged ones) = no progress rule
        if progress_window_seconds is not None and (isinstance(progress_window_seconds, bool) or not isinstance(
                progress_window_seconds, (int, float)) or not 0 < progress_window_seconds < self.stop_at_seconds):
            raise ValueError(f'progress_window_seconds must be a positive number below stop_at_seconds, '
                             f'got {progress_window_seconds!r}')
        self.progress_window_seconds = progress_window_seconds
        self._stop_said = False            # the owner's Stop is written to the live log once, however often it is checked
        self._clock, self._started = clock, clock()
        self._last_progress = self._started
        from .queueing import OWNER_BUILD_HEARTBEAT_SECONDS
        self._last_heartbeat, self._heartbeat_every = self._started, OWNER_BUILD_HEARTBEAT_SECONDS
        self.delivering = False            # a finished build whose worker died: what is left is the gates and the commit (checkpoint)
        self.checks = 0
        self.model_calls = 0
        self.labels: dict[str, str] = {}    # task -> the live log's line instead of TASK_LABELS, while a stage says so (core.log_labels)
        self.recorder = None  # agent_os BuildAgentRecorder (durable agent task graph), optional
        # Writes the attempt ledger so far (idempotent). Called at every model
        # call and check round so a killed worker's metered calls survive it.
        self.flush = None

    @classmethod
    def owner_staged(cls, jobs, build_id: str, *, clock=time.monotonic, used_seconds: float = 0.0) -> 'BuildControl':
        """The owner's staged build (the owner, 2026-12-12: no time limit to finish; queueing.OWNER_BUILD_*): it is not
        stopped at BUILD_STOP_AT_SECONDS. It ends only when nothing has progressed for OWNER_BUILD_PROGRESS_WINDOW_SECONDS,
        or at the absolute OWNER_BUILD_CEILING_SECONDS that releases a dead worker's job.

        The ceiling is PER BUILD, not per run (the owner, 2026-12-12 evening: "2 לכל בניה"): `used_seconds` is the time
        since the build's FIRST start (PostgresBuildRepository.seconds_since_first_start), so a recovery run gets only
        what is left of it, and its repair cutoff and stream walls count from that start too. A build whose time is used
        up stops at its first checkpoint as build_timeout. The progress window starts afresh with the run."""
        from .queueing import (OWNER_BUILD_CEILING_SECONDS, OWNER_BUILD_PROGRESS_WINDOW_SECONDS,
                               OWNER_BUILD_REPAIR_UNTIL_SECONDS)
        if isinstance(used_seconds, bool) or not isinstance(used_seconds, (int, float)) or not used_seconds >= 0:
            raise ValueError(f'used_seconds must be a number of seconds >= 0, got {used_seconds!r}')
        control = cls(jobs, build_id, repair_until_seconds=OWNER_BUILD_REPAIR_UNTIL_SECONDS,
                      stop_at_seconds=OWNER_BUILD_CEILING_SECONDS,
                      progress_window_seconds=OWNER_BUILD_PROGRESS_WINDOW_SECONDS, clock=clock)
        control._started -= used_seconds   # the build's first start, on this run's clock
        return control

    def progress(self) -> None:
        """Something moved: a streamed byte (a ping included), a build event, a check round. Only the owner's staged
        build keeps the time; every other build reads no clock here (its behaviour is the one before).

        Review of #720 (A, N2): the owner's model step may stream for an hour with no step boundary, so no heartbeat, and
        maintenance.recover_lost_running requeues a running build whose heartbeat is 15 minutes old. His build's progress
        refreshes the heartbeat at most once in OWNER_BUILD_HEARTBEAT_SECONDS. A refused heartbeat (the build is no longer
        running) raises StaleWorker, a BaseException, out of the stream: the worker stops. Any other error is logged."""
        if self.progress_window_seconds is not None:
            now = self._clock()
            self._last_progress = now
            if now - self._last_heartbeat >= self._heartbeat_every:
                self._last_heartbeat = now
                self._heartbeat()

    def _heartbeat(self) -> None:
        beat = getattr(self._jobs, 'checkpoint', None)
        if beat is None:
            return
        try:
            beat(self.build_id)        # heartbeat_at = now(); its stop flag is read at the next step boundary
        except Exception:
            _log.warning('heartbeat from progress failed for %s', self.build_id, exc_info=True)

    def since_progress(self) -> float:
        return self._clock() - self._last_progress

    def flush_attempts(self) -> None:
        if self.flush is None:
            return
        try:
            self.flush()
        except Exception:
            _log.warning('attempt ledger flush failed for %s', self.build_id, exc_info=True)
            raise  # Financial write-ahead is mandatory; customer logs remain best effort.

    def log(self, kind: str, message: str) -> None:
        self.progress()
        add = getattr(self._jobs, 'add_event', None)
        if add is None:
            return
        try:
            add(self.build_id, kind, message)
        except Exception:  # pragma: no cover - logging must never fail a build
            _log.warning('build event write failed for %s', self.build_id, exc_info=True)

    def elapsed(self) -> float:
        return self._clock() - self._started

    def seconds_to_run_again(self) -> float:
        """Around a check that runs again because the sandbox runner was busy: the owner's stop is heard, and the seconds to the build's own
        end. It counts as progress (at most two a check, all inside the build's stop time): the window without progress is for a build
        that hangs, and the round goes on after this. The time itself ends nothing here, a round is never cut in its middle."""
        self._stopped_by_its_owner()
        self.progress()
        return self.time_left()

    def out_of_repair_time(self) -> bool:
        """True once no new repair round may start (the engine asks before each round)."""
        return self.elapsed() >= self.repair_until_seconds

    def time_left(self) -> float:
        """Seconds before the hard stop (stop_at_seconds), which is what ends a build whatever it is doing."""
        return self.stop_at_seconds - self.elapsed()

    def room_for_optional_work(self) -> float:
        """Seconds a long optional step (the game's videos) may still take: the time left, less the room of ONE repair round and of the judging
        after the last repair may start. Both are stop_at_seconds - repair_until_seconds, the room these constants already keep behind the
        last repair (owner's staged build: 2 x 900 s, so the step ends by the 60th of the 90 minutes and a repair can still start and be judged)."""
        return self.time_left() - 2 * (self.stop_at_seconds - self.repair_until_seconds)

    def log_stopped_in_a_model_step(self) -> None:
        """Review of #720 (A, N1): the router ends the build when the stop time cuts a model's answer (BuildDeadline);
        the live log says so in the owner's words, as checkpoint() does for a stop between steps."""
        minutes = int(self.stop_at_seconds // 60)
        self.log('info', f'הבנייה הגיעה למגבלת הזמן שלה ({minutes} דקות) בזמן שהמודל עוד ענה, ונעצרה. '
                         'נחויב רק מה שכבר נוצל. אפשר לנסות שוב מנקודת השמירה.')

    def new_work(self) -> None:
        """A model call or a round of checks is about to start: past the build's stop time a build that only had to be delivered is stopped like
        every other. The owner's 90 minutes hold for all of it."""
        if self.delivering and self.elapsed() >= self.stop_at_seconds:
            self.delivering = False

    def checkpoint(self) -> None:
        if self.progress_window_seconds is not None and self.since_progress() >= self.progress_window_seconds:
            idle = int(self.since_progress())
            minutes = int(self.progress_window_seconds // 60)
            self.log('info', f'לא הייתה שום התקדמות בבנייה במשך {minutes} דקות, ולכן היא נעצרה. '
                             'נחויב רק מה שכבר נוצל. אפשר לנסות שוב.')
            raise BuildDeadline(f'build {self.build_id} stopped: no progress for {idle} s (the owner\'s progress window, '
                                f'{int(self.progress_window_seconds)} s), after {int(self.elapsed())} s')
        if self.elapsed() >= self.stop_at_seconds:
            if self.delivering:                       # nothing is started any more: only the owner's own stop ends it
                return self._stopped_by_its_owner()
            minutes = int(self.stop_at_seconds // 60)
            self.log('info', f'הבנייה נמשכה יותר מ-{minutes} דקות ונעצרה. נחויב רק מה שכבר נוצל. אפשר לנסות שוב.')
            raise BuildDeadline(f'build {self.build_id} stopped after {int(self.elapsed())} s '
                                f'(limit {int(self.stop_at_seconds)} s)')
        self._stopped_by_its_owner()

    def _stopped_by_its_owner(self) -> None:
        asked = getattr(self._jobs, 'checkpoint', None) or getattr(self._jobs, 'cancel_requested', None)
        if asked is None:
            return
        try:
            stop = asked(self.build_id)
        except Exception:
            _log.warning('cancel check failed for %s', self.build_id, exc_info=True)
            return
        if stop and self._stop_said:
            raise BuildCancelled(f'build {self.build_id} stopped by its owner')
        self._stop_said = bool(stop)
        if stop:
            self.log('cancel', 'הבנייה נעצרה לבקשתך. נחויב רק מה שכבר נוצל.')
            raise BuildCancelled(f'build {self.build_id} stopped by its owner')

    # Installed on RoutedModelGateway.before_call.
    def before_model_call(self, task: str) -> None:
        self.new_work()
        self.checkpoint()
        self.flush_attempts()
        self.model_calls += 1
        if task in self.labels:
            self.log('model', self.labels[task])
        else:
            self.log('model', TASK_LABELS.get(task, 'שולח בקשה למודל'))
        if self.recorder is not None:
            self.recorder.on_model(task)


QUEUE_WAIT_READ_SECONDS = 2.0      # the longest a build waits for the read of its own queue wait


def _queue_wait(jobs, build_id: str) -> tuple[int | None, str | None, bool | None]:
    """_read_queue_wait, given up after QUEUE_WAIT_READ_SECONDS. The read runs in its own thread, so nothing it waits for (a
    pool with no free connection, a slow query, a dead network) can hold the build; a late answer is ignored."""
    try:
        answer: list = []
        reader = threading.Thread(target=lambda: answer.append(_read_queue_wait(jobs, build_id)), daemon=True)
        reader.start()
        reader.join(QUEUE_WAIT_READ_SECONDS)
        if answer:
            return answer[0]
        _log.warning('queue wait not read for %s: no answer in %s s', build_id, QUEUE_WAIT_READ_SECONDS)
        return None, f'not read: no answer in {QUEUE_WAIT_READ_SECONDS:g} s', None
    except Exception as exc:               # a measurement never fails a build
        return None, f'not read: {type(exc).__name__}', None


def _read_queue_wait(jobs, build_id: str) -> tuple[int | None, str | None, bool | None]:
    """(milliseconds from the build's creation to its FIRST start, on the database clock, or None; why it is not known, or
    None; whether this run goes on from an earlier one, or None when that was not read). started_at is kept across a
    recovery requeue, so a recovered build still reads its first wait. A run goes on from an earlier one after a recovery
    (recovery_attempts) or as a continued build (resume_from): read here because a run can end before it reads its claim."""
    pool = getattr(jobs, 'pool', None)
    if pool is None:
        return None, 'this jobs repository has no database pool', None
    try:
        with pool.connection() as conn:
            row = conn.execute('SELECT EXTRACT(EPOCH FROM (started_at - created_at))::float8, '
                               'recovery_attempts > 0 '
                               "OR COALESCE(jsonb_typeof(evidence_json->'resume_from') = 'object', false) "
                               'FROM build_jobs WHERE id = %s', (build_id,)).fetchone()
        if row is None:
            return None, 'the build has no job row', None
        if row[0] is None:
            return None, 'the build row has no start time', bool(row[1])
        return round(float(row[0]) * 1000), None, bool(row[1])
    except Exception as exc:
        _log.warning('queue wait not read for %s', build_id, exc_info=True)
        return None, f'not read: {type(exc).__name__} from the database', None


class StageTimer:
    """How long each stage of ONE worker run took, for the build's evidence (`stage_timing`), and how long the build waited
    in the queue. A stage is a phase the worker reports (worker_tasks._report_phase); STARTING is the time from the claim
    to the first one, and the last stage runs until the terminal evidence is written, settlement included.

    It costs a build one primary-key read (given up after QUEUE_WAIT_READ_SECONDS) and a clock read per phase. mark() and evidence() never raise: a stage that
    could not be measured is named in the evidence, and the build goes on."""

    def __init__(self, jobs, build_id: str, *, clock=time.monotonic):
        self._jobs, self._clock, self._build_id = jobs, clock, build_id
        self._marks: list[tuple[str, float]] = [('STARTING', clock())]
        self._error: str | None = None
        self._queue_wait_ms, self._queue_wait_note, self._continued = None, 'not read', None

    def read_build(self) -> None:
        """The queue wait and whether an earlier run exists. Apart from the constructor, so the clock starts at the claim
        and the worker's first heartbeat does not wait for a database read."""
        self._queue_wait_ms, self._queue_wait_note, self._continued = _queue_wait(self._jobs, self._build_id)

    def mark(self, stage: str) -> None:
        """`stage` starts now, so the stage before it ends now."""
        try:
            self._marks.append((str(stage), self._clock()))
        except Exception as exc:
            self._error = type(exc).__name__
            _log.warning('stage %s not timed for %s', stage, self._build_id, exc_info=True)

    def current(self) -> str:
        """The stage that is running now (E05: a round of checks goes back to the stage it interrupted)."""
        return self._marks[-1][0]

    def evidence(self, *, partial: bool = False) -> dict:
        """`partial`: this run went on from an earlier one (a recovery or a continued build), so its stages are not the
        whole build and the report leaves them out of the percentiles."""
        try:
            if self._error:
                raise RuntimeError(self._error)
            # offsets are rounded, not differences, so the stages always add up to run_ms
            start = self._marks[0][1]
            offsets = [round((at - start) * 1000) for _, at in self._marks] + [round((self._clock() - start) * 1000)]
            stages: dict[str, int] = {}
            for (stage, _), begin, end in zip(self._marks, offsets, offsets[1:]):
                stages[stage] = stages.get(stage, 0) + end - begin
            measured = {'stages': [{'stage': s, 'ms': ms} for s, ms in stages.items()], 'run_ms': offsets[-1],
                        'ended_in': self._marks[-1][0]}
        except Exception as exc:
            _log.warning('stage timing failed for %s', self._build_id, exc_info=True)
            measured = {'not_measured': str(exc) or type(exc).__name__}
        # version 2 (E05): in version 1 (#951 alone) the five customer phases also held the stages that now have a name of
        # their own (build_stages.STAGES), so the times of the two versions are not comparable
        return {'version': 2, 'partial': bool(partial) or self._continued is True, **measured, 'queue_wait_ms': self._queue_wait_ms,
                **({'queue_wait_note': self._queue_wait_note} if self._queue_wait_note else {})}


# bld_c64120ec (2026-11-30): the progress log showed the customer "remote verification failed: unit tests at
# tests/test_site.py:143". The sandbox's own failures are said in a plain Hebrew sentence; any other failure keeps its text.
_PLAIN_SANDBOX_REASONS = {
    'verification_failed': 'בדיקה אוטומטית של האתר נכשלה',
    'remote_verification_failed': 'בדיקה אוטומטית של האתר נכשלה',
    'build_command_failed': 'בניית האתר נכשלה',
    'remote_build_failed': 'בניית האתר נכשלה',
}


def plain_reason(failure) -> str:
    if failure is None:
        return ''
    from .failure_taxonomy import failure_type
    message = getattr(failure, 'message', '') or ''
    plain = _PLAIN_SANDBOX_REASONS.get(failure_type(message, str(getattr(failure, 'acceptance_id', '') or '')))
    return plain if plain else message[:180]


class ControlledExecutor:
    """Wraps the outermost executor: checkpoint before each run, one log line
    after it (passed, or how many checks failed and the first reason)."""

    def __init__(self, inner, control: BuildControl):
        self._inner = inner
        self._control = control
        self._passed: set[str] = set()     # fingerprints of the versions that passed the whole chain here
        self._motion: dict | None = None   # visual_qa.motion of this build or modification, once
        self.failure_unsaid = False        # True: a failed check repairs nothing and delivers the version before it, so the live log says no "repairing" (game_free/collect_videos)

    def motion_once(self, repository) -> dict:
        """visual_qa.motion (evidence only, PR-1 of the visual plan): the one motion pass of this build or modification.
        The build and the modification both wrap their verification here; each worker path calls this once, after its
        engine returned, with the version it keeps (visual_qa.motion_after_verification). It runs only when that very
        version passed the whole chain through this executor, never inside a round, and a second call runs nothing."""
        if self._motion is None:
            from .visual_qa import final_motion, motion_not_run
            if _fingerprint(repository) not in self._passed:
                self._motion = motion_not_run('the version that is kept did not pass the whole verification in this run: '
                                              'the motion pass runs only on one that did')
            else:
                # S-2: a stop order (cancel, hard stop) issued after the last round's checkpoint is honoured before the
                # browser run starts; it raises BuildCancelled / BuildDeadline and nothing is recorded as run
                self._control.checkpoint()
                self._motion = final_motion(self._inner, repository, self._control.time_left)
        return self._motion

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        self._control.new_work()
        self._control.checkpoint()
        self._control.checks += 1
        n = self._control.checks
        report = self._inner.execute(repository=repository, spec=spec)
        if getattr(report, 'passed', False):          # visual_qa.motion runs only on a version that passed (motion_once)
            self._passed.add(_fingerprint(repository))
        self._control.flush_attempts()
        from .autonomous_core import _ends_not_run
        failures = list(getattr(report, 'failures', None) or [])
        if self._control.recorder is not None:
            reason = (getattr(failures[0], 'message', '') if failures else '') or 'all checks passed'
            self._control.recorder.on_check(bool(getattr(report, 'passed', False)), reason)
        if getattr(report, 'passed', False):
            self._control.log('check', f'סבב בדיקות {n}: כל הבדיקות עברו')
        elif _ends_not_run(report):
            self._control.log('check', f'סבב בדיקות {n}: בדיקה לא רצה, כי מערכת הבדיקות הייתה עסוקה.')
        elif not self.failure_unsaid:
            first = failures[0] if failures else None
            reason = plain_reason(first)
            self._control.log('check', f'סבב בדיקות {n}: {len(failures) or 1} נכשלו'
                                       + (f' — {reason}' if reason else '') + '. מתקן.')
        return report


def _fingerprint(repository) -> str:
    from .autonomous_core import AutonomousProductEngine
    return AutonomousProductEngine._fingerprint(dict(repository or {}))


def install(engine, gateway, control: BuildControl):
    """Attach the control to a live engine and its gateway. Returns the engine."""
    if hasattr(gateway, 'before_call'):
        gateway.before_call = control.before_model_call
        gateway.time_left = control.time_left       # review of #645 (S2): a stream never outlives the build's stop time
        gateway.on_progress = control.progress      # the owner 2026-12-12: a streamed byte is progress
        gateway.on_build_stop = control.log_stopped_in_a_model_step
        gateway.stop_check = control.checkpoint     # a step that buys for minutes asks before each paid request (the game's videos)
        gateway.on_note = control.log               # a step says in the live log what it got (the game's videos)
        gateway.optional_time_left = control.room_for_optional_work
    if getattr(engine, 'executor', None) is not None:
        from .behavior_acceptance import find_in_chain
        from .verification_group import VerificationGroup
        group = find_in_chain(engine.executor, VerificationGroup)
        if group is not None:
            group.seconds_to_run_again = control.seconds_to_run_again
        engine.executor = ControlledExecutor(engine.executor, control)
    # the repair loop asks before each round (autonomous_core): a build that is out of time stops repairing and is
    # judged on its best version, instead of starting a round the queue would kill
    getattr(engine, 'core', engine).out_of_time = control.out_of_repair_time
    getattr(engine, 'core', engine).time_left = control.time_left
    getattr(engine, 'core', engine).log_labels = control.labels
    return engine


class ModificationJobs:
    """The control surface of a change (modification), same shape as the
    build repository's: heartbeat + stop flag, live log, stop request."""

    def __init__(self, pool):
        self.pool = pool

    def add_event(self, modification_id: str, kind: str, message: str) -> None:
        with self.pool.connection() as conn:
            with conn.transaction():
                conn.execute("INSERT INTO build_events(build_id, kind, message, job_kind) VALUES (%s, %s, %s, 'modification')",
                             (modification_id, kind, str(message)[:600]))

    def checkpoint(self, modification_id: str) -> bool:
        with self.pool.connection() as conn:
            with conn.transaction():
                row = conn.execute("UPDATE modification_requests SET heartbeat_at = now() WHERE id = %s "
                                   "RETURNING cancel_requested_at IS NOT NULL", (modification_id,)).fetchone()
        return bool(row and row[0])

    def request_cancel(self, modification_id: str, project_id: str, *, requested_by: str) -> str:
        with self.pool.connection() as conn:
            with conn.transaction():
                row = conn.execute("SELECT status FROM modification_requests WHERE id = %s AND project_id = %s FOR UPDATE",
                                   (modification_id, project_id)).fetchone()
                if row is None:
                    raise KeyError('modification not found or access denied')
                if row[0] == 'QUEUED':
                    conn.execute("UPDATE modification_requests SET status = 'CANCELLED', completed_at = now(), "
                                 "error_code = 'cancelled_by_user', cancel_requested_at = now() WHERE id = %s",
                                 (modification_id,))
                    conn.execute("INSERT INTO build_events(build_id, kind, message, job_kind) VALUES (%s, 'cancel', %s, 'modification')",
                                 (modification_id, 'השינוי בוטל לפני שהתחיל. לא נוצלו קרדיטים.'))
                    return 'cancelled'
                if row[0] == 'RUNNING':
                    conn.execute("UPDATE modification_requests SET cancel_requested_at = COALESCE(cancel_requested_at, now()) "
                                 "WHERE id = %s", (modification_id,))
                    conn.execute("INSERT INTO build_events(build_id, kind, message, job_kind) VALUES (%s, 'cancel', %s, 'modification')",
                                 (modification_id, 'התקבלה בקשת עצירה. השינוי ייעצר בסיום הצעד הנוכחי.'))
                    return 'cancel_requested'
                return row[0]

    def events(self, modification_id: str, project_id: str, *, after: int = 0, limit: int = 200) -> list[dict]:
        with self.pool.connection() as conn:
            if conn.execute("SELECT 1 FROM modification_requests WHERE id = %s AND project_id = %s",
                            (modification_id, project_id)).fetchone() is None:
                raise KeyError('modification not found or access denied')
            rows = conn.execute("SELECT seq, at, kind, message FROM build_events WHERE build_id = %s "
                                "AND job_kind = 'modification' AND seq > %s ORDER BY seq LIMIT %s",
                                (modification_id, int(after), int(limit))).fetchall()
        return [{'seq': r[0], 'at': r[1].isoformat() if r[1] else None, 'kind': r[2], 'message': r[3]} for r in rows]
