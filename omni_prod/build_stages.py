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
    'STARTING': 'from the claim: the contract check, the preflight and the recovery record',
    'PLANNING': 'the build contract and the project memory',
    'INFRASTRUCTURE': "the generated app's own infrastructure (contract-bound builds only)",
    'ASSEMBLING': 'the product decisions, the rights check, the engine with what is installed on it, the budget, the save point read back',
    'ASSETS': "the plan's required pictures and media (the site pictures of the owner's account are drawn in PREPARING and GENERATING)",
    'PREPARING': "the pictures matched (one may be made again) and placed, the final request, the gates installed; for the owner's account, the hero, symbol, share and story pictures",
    'GENERATING': "the specification and the first version of the code, with the code writer's own tool runs, until the first round of checks; for the owner's account, the pictures of a site's steps and services",
    'CHECKING': "the build's rounds of checks: the whole chain, the sandbox and the reviewers in it",
    'REPAIRING': 'from a failed round of checks to the next round',
    'REVIEWING': 'what may still improve a finished product: the crew review, the game picture reviewer, clips already paid for',
    'VERIFYING': 'the quality, security, rights and release gates',
    'SAVING': 'the repository files, the saved version, the motion pass and the evidence',
    'SETTLING': "billing and the gates' reports, until the final state is written; a build that raised is settled inside the stage it stopped in",
}
CUSTOMER_PHASES = ('PLANNING', 'INFRASTRUCTURE', 'ASSETS', 'GENERATING', 'VERIFYING')


def time_checks(engine, timer) -> None:
    """Split GENERATING: the engine's rounds of checks are timed as CHECKING and what follows a failed one as REPAIRING.

    The outermost executor's own `execute` is timed in place, on that one object: no object is added to the chain, so what walks
    it meets the same ones. The object now holds `execute` among its own attributes, so code that copies a gate's attributes must
    leave that one out (codegen_tools._on_top does). Called after the last gate is installed, right before the engine runs; a gate
    installed later would be outside the timing. The arguments, the report and any exception pass through unchanged. A chain that
    cannot be timed is logged, and its time stays under GENERATING.

    A round that raised leaves the build in CHECKING, where it stopped; a review that goes on after such an error is back in REVIEWING.
    A resumed build (`partial`, out of the percentiles) may start with a repair, which is then under GENERATING, or, when its first
    round raised and the engine went on, under CHECKING."""
    try:
        executor = getattr(getattr(engine, 'core', engine), 'executor', None)
        run = getattr(executor, 'execute', None)
        if not callable(run):
            return

        def execute(*args, **kwargs):
            before = timer.current()
            timer.mark('CHECKING')
            try:
                report = run(*args, **kwargs)
            except BaseException:
                if before == 'REVIEWING':
                    timer.mark(before)
                raise
            repairs = before != 'REVIEWING' and not getattr(report, 'passed', False)
            timer.mark('REPAIRING' if repairs else before)
            return report
        executor.execute = execute
    except Exception:                                  # a measurement never fails a build
        _log.warning('the rounds of checks are not timed apart', exc_info=True)
