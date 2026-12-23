"""Probe manifest (Michael 2026-11-10, conditions 1, 2, 5 before the frozen run).

Every probe the build is judged by, with two declared properties -- declared here, never inferred from code:
  reads_source  None, or the reason the SERVED page cannot show what this probe checks (it reads source files)
  critical      True when a quarantine of this probe must never release silently (Hebrew page served LTR,
                a fabricated tel/WhatsApp, a missing alt). A critical probe in quarantine withdraws release_ready.

tests/test_frozen_run_conditions_20261110.py fails when a static check is missing here, when a check reads source
without a declaration, when the declaration here and the @reads_source decorator disagree, or when the critical set
is empty. Six probes read source: the five code checks in skills_runtime and the secret scan in the quality gate.
"""
from __future__ import annotations

PROBES: dict[str, dict] = {
    # ---- markup probes: judge the SERVED page (preview smoke) ----
    '_rtl_for_hebrew': {'skill': 'skill.text_locale', 'reads_source': None, 'critical': True},
    # critical: a reversed range shows closing hours as opening hours -- wrong information on the served page
    '_time_ranges_isolated': {'skill': 'skill.text_locale', 'reads_source': None, 'critical': True},
    '_invented_contact': {'skill': 'skill.copy_quality', 'reads_source': None, 'critical': True},   # tel, wa.me, street
    '_images_without_alt': {'skill': 'skill.accessibility', 'reads_source': None, 'critical': True},
    '_unlabelled_inputs': {'skill': 'skill.accessibility', 'reads_source': None, 'critical': False},
    '_placeholder_copy': {'skill': 'skill.copy_quality', 'reads_source': None, 'critical': False},
    '_styled_page': {'skill': 'skill.visual_design', 'reads_source': None, 'critical': False},
    # ---- code probes: the defect exists only in source ----
    '_no_browser_dialogs': {'skill': 'skill.form_validation', 'critical': False,
                            'reads_source': 'alert()/confirm()/prompt() are JavaScript calls: they exist only in code'},
    '_unguarded_int_conversion': {'skill': 'skill.data_integrity', 'critical': False,
                                  'reads_source': 'int() of request input is server code'},
    '_escape_once': {'skill': 'skill.text_locale', 'critical': False,
                     'reads_source': 'html.escape() before an INSERT is server code'},
    '_innerhtml_interpolation': {'skill': 'skill.text_locale', 'critical': False,
                                 'reads_source': 'innerHTML with interpolation is a script-level XSS pattern'},
    '_sql_string_formatting': {'skill': 'skill.security_basics', 'critical': False,
                               'reads_source': 'SQL built with f-strings/format is server code'},
    # ---- outside skills_runtime ----
    'quality_gate.secret_scan': {'skill': 'quality_gate', 'critical': False,
                                 'reads_source': 'a hard-coded key is in source files, never in the served page'},
}

# ---- the owner's checks of skills that were guidance only (omni_prod/skill_checks.py; OMNI_SKILL_CHECKS, off by default) ----
# A table of its own: PROBES is what every build is judged by, and with the flag off nothing below runs.
#   same_as_gate  the gate that runs the same scan: a finding it reports or repairs is not reported a second time here.
#   repairs  True: in mode `repair` a finding blocks the round and goes to the repair. False: report-only, and `why` says why.
#   No check repairs today, so `repair` acts as `report`. One is turned to True only after calibration on real builds and the owner's decision.
_SCREEN_SCAN = 'the scan of the scripts and the server (app_states) reads source: a state that is not on the screen now is only in code'
_ACCUSED = 'the review of 2026-12-23 wrote good products it accused: '
SKILL_CHECK_PROBES: dict[str, dict] = {
    '_message_never_returns': {'skill': 'skill.ui_states', 'critical': False, 'repairs': False,
                               'reads_source': 'a timer that hides a message is a script; the served DOM shows only the first moment',
                               'why': _ACCUSED + 'a message shown once by design (a greeting, a flash after a full post, one answer) looks the same in the script'},
    '_second_send_open': {'skill': 'skill.ui_states', 'critical': False, 'repairs': False,
                          'reads_source': 'whether a button is disabled during a request is decided in the script',
                          'why': 'the review policy says rapid repeated clicks are advisory (product_review._REVIEW_SYSTEM)'},
    '_data_states_missing': {'skill': 'skill.ui_states', 'critical': False, 'repairs': False, 'reads_source': _SCREEN_SCAN, 'same_as_gate': 'APP_STATES',
                             'why': 'it asks for the data-state marker: a page that shows the state without the marker is a false alarm'},
    '_server_error_exposed': {'skill': 'skill.error_resilience', 'critical': False, 'repairs': False, 'reads_source': _SCREEN_SCAN, 'same_as_gate': 'APP_STATES',
                             'why': 'measured false alarms of the scan: a traceback written to a local log file, and a send_error the product overrides to answer JSON'},
    '_failed_request_silent': {'skill': 'skill.error_resilience', 'critical': False, 'repairs': False, 'reads_source': _SCREEN_SCAN, 'same_as_gate': 'APP_STATES',
                             'why': 'measured false alarms of the scan: a failure caught in another script, a Promise.all, a wrapper or a service worker is read as not caught'},
    '_failed_answer_shown': {'skill': 'skill.error_resilience', 'critical': False, 'repairs': False, 'reads_source': _SCREEN_SCAN, 'same_as_gate': 'APP_STATES',
                             'why': 'measured false alarms on 148AI\'s own console: an error turned into a sentence by a function (explain(e)) is '
                                    'read as the raw error, and a service worker that passes an answer on is asked for a status check'},
    '_request_can_drop': {'skill': 'skill.error_resilience', 'critical': False, 'repairs': False,
                          'reads_source': 'an exception nobody catches is server code: the page shows it only when it happens',
                               'why': _ACCUSED + 'a handler can be wrapped from outside in ways a scan of the source does not follow'},
    '_excluded_sign_in_page': {'skill': 'skill.request_fidelity', 'critical': False, 'repairs': False, 'reads_source': None,
                               'why': _ACCUSED + 'a request can keep a private area in words no list holds ("with a personal code")'},
    '_excluded_sign_in_route': {'skill': 'skill.request_fidelity', 'critical': False, 'repairs': False,
                                'reads_source': 'a route is server code: no page has to link to it',
                               'why': _ACCUSED + 'as _excluded_sign_in_page: whether the request keeps a private area is read from free text'},
    '_page_in_another_language': {'skill': 'skill.request_fidelity', 'critical': False, 'repairs': False, 'reads_source': None,
                               'why': _ACCUSED + 'a request can ask for another language in words no list holds ("for the American market")'},
    '_excluded_integration_on_page': {'skill': 'skill.request_fidelity', 'critical': False, 'repairs': False, 'reads_source': None,
                               'why': _ACCUSED + 'a customer can ask in words for one payment button after the brief excluded payments'},
    '_query_per_row': {'skill': 'skill.performance_basics', 'critical': False, 'repairs': False,
                       'reads_source': 'how many queries a request runs is server code; the page looks the same',
                       'why': 'how much it costs depends on the number of rows and on where the database is, and the source says neither: on a SQLite file in the same process it is small'},
    '_page_code_heavy': {'skill': 'skill.performance_basics', 'critical': False, 'repairs': False, 'reads_source': None,
                         'why': 'the limit is the round number of the skill text (about 150 KB), not a measured one'},
    '_site_without_title': {'skill': 'skill.landing_conversion', 'critical': False, 'repairs': False, 'reads_source': None,
                            'why': 'not calibrated on real builds yet, as every check here'},
    '_search_result_text': {'skill': 'skill.landing_conversion', 'critical': False, 'repairs': False, 'reads_source': None,
                            'why': 'a search engine cuts by width and not by characters, and the page itself works: not worth a repair round'},
    '_business_data_missing': {'skill': 'skill.landing_conversion', 'critical': False, 'repairs': False, 'reads_source': None,
                               'why': 'the visitor sees no difference on the page: not worth a repair round'},
}

_FLAG_ONLY = {'site_auth_v2': ()}
from .feature_flags import SITE_AUTH_V2 as _SITE_AUTH_V2  # noqa: E402
if _SITE_AUTH_V2:
    PROBES['_auth_source_rules'] = {'skill': 'skill.site_auth', 'critical': True, 'flag': 'site_auth_v2',
                                    'reads_source': 'password hashing and credentials in logs/URLs are server code'}

# JSON-LD schema: there is no JSON-LD probe yet. It is NOT added before the frozen run (a new gate would change the
# baseline being measured); when it is added it is declared critical here in the same PR.
NOT_YET_PROBED = ('json_ld_schema',)


def critical_probes() -> frozenset[str]:
    return frozenset(name for name, p in PROBES.items() if p['critical'])


def is_critical(probe: str | None) -> bool:
    return bool(probe) and PROBES.get(probe, {}).get('critical', False)
