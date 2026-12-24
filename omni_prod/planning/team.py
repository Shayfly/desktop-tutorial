"""Which agents a plan-driven build gets, by the product (OMNI_PLAN_DRIVEN=owner).

Fifteen tasks are the build itself and are in every web plan (planning/architect.web_graph). The members here are added only
when the approved contract calls for them, and each one answers for a check the platform already runs on such a product and
whose result nobody in the plan answered for. No new check, no model call and no cost: a member that finds a fault says so on
its own task (failure_policy continue_advisory) and stops nothing; what may stop a release is still the release policy's.

Rules over the contract, no model: the same contract always gets the same team. This is not a registry: the agents, their
skills and their status are agent_os.agents' and the registries'.
"""
from __future__ import annotations

RTL_LANGUAGES = frozenset({'he', 'ar'})


def members(contract) -> list[dict]:
    """[{'stage', 'agent', 'because'}] beyond the fifteen, in the order of their task ids."""
    app = contract.product_family == 'web_app'
    out = []
    rtl = sorted(RTL_LANGUAGES & set(contract.languages))
    if rtl:
        out.append({'stage': 'rtl', 'agent': 'localization_rtl_agent', 'because': f"the product is in {', '.join(rtl)}"})
    if app:
        out.append({'stage': 'app_states', 'agent': 'ux_ui_design_agent',
                    'because': 'an application reads data: its screens have loading, empty and error states'})
    if app and contract.complexity != 'simple':
        out.append({'stage': 'data', 'agent': 'database_agent',
                    'because': f'a {contract.complexity} application: the records it writes are read back'})
    return out


def checked(stage: str, evidence: dict) -> tuple[bool | None, str]:
    """What the build's own evidence says of a member's check: passed, failed, or None when it did not judge this version."""
    if stage == 'app_states':
        last = (evidence.get('app_states') or {}).get('last') or {}
        said = str(last.get('reason') or f"{last.get('data_screens')} data screens, {last.get('findings_total')} findings")
        return {'pass': True, 'fail': False}.get(last.get('status')), said if last else 'the check did not run'
    if stage == 'data':
        last = (evidence.get('behavior_acceptance') or {}).get('last') or {}
        kinds = {'data_create', 'data_read'}
        covered, missing = kinds & set(last.get('covered_kinds') or ()), kinds & set(last.get('missing_kinds') or ())
        if missing:
            return False, 'no step passed for ' + ', '.join(sorted(missing))
        return (True, 'steps that create and read records passed') if covered == kinds else (None, 'the steps were not run')
    raise ValueError(f'stage {stage!r} has no check here')


__all__ = ['members', 'checked']
