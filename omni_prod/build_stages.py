"""The named stages of one build, in the order the worker runs them (E05).

One list, so the worker's marks, the timing report and the plan for splitting worker_tasks.py use the same names. The time of
each stage is recorded by E13's build_control.StageTimer, in the evidence key `stage_timing`; this module records nothing itself.

A stage is not a customer phase. The five CUSTOMER_PHASES are what `_report_phase` writes to the build row and the customer's
progress line reads; the other stages exist only in the evidence. A new stage here never reaches the customer.
"""
from __future__ import annotations

import logging

_log = logging.getLogger(__name__)

STAGES = {
    'STARTING': 'the claim, the contract check, the preflight and the recovery record',
    'PLANNING': 'the build contract and the project memory',
    'INFRASTRUCTURE': "the generated app's own infrastructure (contract-bound builds only)",
    'ASSEMBLING': 'the product decisions, the rights check, the engine with what is installed on it, the budget, the save point read back',
    'ASSETS': "the plan's required pictures and media",
    'PREPARING': 'the pictures matched and placed in the request, the final request, the gates installed',
    'GENERATING': 'the specification and the first version of the code, until the first round of checks',
    'CHECKING': 'every round of checks: the whole chain, the sandbox and the reviewers in it',
    'REPAIRING': 'from a failed round of checks to the next round',
    'REVIEWING': 'what may still improve a finished product: the crew review, the game picture reviewer, clips already paid for',
    'VERIFYING': 'the quality, security, rights and release gates',
    'SAVING': 'the repository files, the saved version, the motion pass and the evidence',
    'SETTLING': "billing and the gates' reports, until the final state is written",
}
CUSTOMER_PHASES = ('PLANNING', 'INFRASTRUCTURE', 'ASSETS', 'GENERATING', 'VERIFYING')


def time_checks(engine, timer) -> None:
    """Split GENERATING: the engine's rounds of checks are timed as CHECKING and what follows a failed one as REPAIRING.

    The outermost executor's own `execute` is timed in place, on that one object. Nothing is added to the chain, so everything
    that walks it (checkpoints, reviews, gates) meets the same objects. Called after the last gate is installed, right before
    the engine runs; a gate installed later would be outside the timing. The arguments, the report and any exception pass
    through unchanged. A chain that cannot be timed is logged, and its time stays under GENERATING."""
    try:
        executor = getattr(getattr(engine, 'core', engine), 'executor', None)
        run = getattr(executor, 'execute', None)
        if not callable(run):
            return

        def execute(*args, **kwargs):
            before = after = timer.current()
            timer.mark('CHECKING')
            try:
                report = run(*args, **kwargs)
                if before == 'GENERATING' and not getattr(report, 'passed', False):
                    after = 'REPAIRING'
                return report
            finally:
                timer.mark(after)
        executor.execute = execute
    except Exception:                                  # a measurement never fails a build
        _log.warning('the rounds of checks are not timed apart', exc_info=True)
