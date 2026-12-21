"""APP_DESIGN, the design-and-code contract of a generated web app (omni_prod/app_design.py; the audit is
docs/work/web-app-quality-audit.md).

Real path: the real check reads whole generated repositories; the gate wraps the real AutonomousProductEngine's executor;
the production worker job `_run_live_build_job` (tests.test_m3_preview_logic.BuildHarness) writes the evidence, and writes
none when the flag is off. The generator, repairer and sandbox are fakes (no model, no Docker); the gate and the engine
are not.

What is NOT real, said here: no production web-app repository exists in the repository, so the two app pages are written for
this test (tests/fixtures/webapp_quality). `generic_tasks.html` is built to be what an unconstrained model writes: it has a
design system on paper (tokens on :root, 40+ declarations, an @media rule), all three data states, labelled fields. The test
`test_the_generic_page_passes_every_existing_gate` proves the gap on it: every gate that exists today passes it.
Mutations: tests/negative_controls/app_design.json.
"""
from __future__ import annotations

import inspect
import json
import os
import random
import re
import signal
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from omni_prod import app_design as A
from omni_prod.autonomous_core import AutonomousProductEngine, ExecutionReport
from omni_prod.repository_patch import parse_patch
from tests.worker_build_source import worker_build_source

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / 'tests' / 'fixtures' / 'webapp_quality'
GOOD = (FIX / 'good_tasks.html').read_text(encoding='utf-8')
GENERIC = (FIX / 'generic_tasks.html').read_text(encoding='utf-8')
APP = 'אפליקציה לניהול משימות לצוות: התחברות, טבלת משימות ואישור מנהל.'
CONTENT_ONLY = json.loads((ROOT / 'tests' / 'fixtures' / 'site_content_bld_b0eb47a5.json').read_text(encoding='utf-8'))
OWNER = 'usr_GCWlMxENgr9vpwph'


def codes(result) -> set[str]:
    return {f['code'] for f in result['findings']}


def page(text: str) -> dict:
    return {'static/index.html': text}


def changed(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, (old, text.count(old))
    return text.replace(old, new)


class TheGoodPagePasses(unittest.TestCase):
    def test_a_page_that_meets_the_contract_has_no_finding(self):
        result = A.check(page(GOOD))
        self.assertEqual((result['status'], result['screens'], result['findings']), ('pass', 1, []))

    def test_the_generic_page_fails_with_every_page_code(self):
        result = A.check(page(GENERIC))
        self.assertEqual(result['status'], 'fail')
        self.assertEqual(codes(result), {c for c in A.CODES if c != 'APPD_FILE_TOO_LARGE'})
        self.assertEqual(sum(f['code'] == 'APPD_FIELD_TYPE' for f in result['findings']), 2)    # the e-mail and the phone field


class TheGapTheAuditFound(unittest.TestCase):
    def test_the_generic_page_passes_every_existing_gate(self):
        """The measurement behind the audit: what is there today does not see this page as a problem."""
        from omni_prod import app_states
        from omni_prod.skill_units import gate as G
        from omni_prod.skills_runtime import static_findings
        repo = page(GENERIC)
        self.assertEqual(static_findings(repo, {'request': APP}), [])                  # the QA verifier's static checks
        self.assertEqual(app_states.check(repo)['status'], 'pass')                      # loading, empty, error
        for gate in ('G3', 'G4', 'G6', 'HE', 'G10', 'G11', 'G1', 'PRO'):
            with self.subTest(gate=gate):
                self.assertEqual(G.check(gate, repo)['status'], 'pass')


class EachCodeHasItsOwnMutation(unittest.TestCase):
    """The good page with exactly one thing taken away: exactly that code, and no other, appears."""

    def only(self, text, code):
        result = A.check(page(text))
        self.assertEqual(codes(result), {code}, result['findings'])

    def test_tokens_used_only_on_paper(self):
        import re
        root_end = GOOD.index('}', GOOD.index(':root'))
        tokens = dict(re.findall(r'(--[\w-]+):\s*([^;]+);', GOOD[:root_end]))
        body = re.sub(r'var\((--[\w-]+)\)', lambda m: tokens[m.group(1)], GOOD[root_end:])
        self.only(GOOD[:root_end] + body, 'APPD_TOKENS_DECORATIVE')

    def test_no_hover_style(self):
        self.only(changed(GOOD, 'button:hover { background: var(--primary-hover); }\n', ''), 'APPD_NO_CONTROL_STATES')

    def test_no_disabled_style(self):
        self.only(changed(GOOD, 'button:disabled { opacity: .5; cursor: not-allowed; }\n', ''), 'APPD_NO_CONTROL_STATES')

    def test_motion_without_a_reduced_motion_rule(self):
        self.only(changed(GOOD, '@media (prefers-reduced-motion: reduce) { * { transition: none !important; animation: none !important; } }\n', ''),
                  'APPD_MOTION_UNGUARDED')

    def test_a_table_that_cannot_scroll(self):
        self.only(changed(GOOD, '.table-wrap { overflow-x: auto; }\n', ''), 'APPD_TABLE_NOT_SCROLLABLE')

    def test_a_screen_without_main(self):
        self.only(changed(changed(GOOD, '<main>\n', ''), '</main>\n', ''), 'APPD_NO_MAIN_LANDMARK')

    def test_an_email_field_that_is_text(self):
        self.only(changed(GOOD, 'type="email" autocomplete="email" ', ''), 'APPD_FIELD_TYPE')

    def test_a_phone_field_that_is_text(self):
        self.only(changed(GOOD, 'type="tel" autocomplete="tel" inputmode="tel" ', ''), 'APPD_FIELD_TYPE')


class WhatIsNotAFinding(unittest.TestCase):
    def test_black_and_white_shadows_and_surfaces_are_neutral(self):
        shadows = ', '.join(['0 1px 2px rgba(0,0,0,.2)'] * 60)      # sixty neutral literals: enough to tip the count if they were counted
        text = changed(GOOD, 'color: var(--surface); padding: var(--space) 24px;',
                       f'color: #fff; padding: var(--space) 24px; box-shadow: {shadows}; outline-color: rgb(255 255 255);')
        self.assertEqual(A.check(page(text))['status'], 'pass')

    def test_a_few_hard_coded_colours_beside_used_tokens_are_fine(self):
        text = changed(GOOD, '.badge { display: inline-block;', '.badge { border-color: #123456; display: inline-block;')
        self.assertEqual(A.check(page(text))['status'], 'pass')

    def test_no_tokens_at_all_is_the_styled_page_check_not_this_one(self):
        text = changed(GOOD, ':root {', ':not-root {')
        self.assertNotIn('APPD_TOKENS_DECORATIVE', codes(A.check(page(text))))

    def test_a_page_with_nothing_to_operate_is_not_an_app_screen(self):
        result = A.check(page('<!doctype html><html><body><p>שלום</p></body></html>'))
        self.assertEqual((result['status'], result['screens']), ('pass', 0))

    def test_a_motion_free_page_needs_no_reduced_motion_rule(self):
        text = changed(changed(GOOD, 'transition: background-color .2s ease; ', ''),
                       '@media (prefers-reduced-motion: reduce) { * { transition: none !important; animation: none !important; } }\n', '')
        self.assertEqual(A.check(page(text))['status'], 'pass')

    def test_the_stylesheet_the_page_links_counts(self):
        css_start, css_end = GOOD.index('<style>'), GOOD.index('</style>') + len('</style>')
        css = GOOD[css_start + 7:css_end - 8]
        linked = GOOD[:css_start] + '<link rel="stylesheet" href="styles.css">' + GOOD[css_end:]
        self.assertEqual(A.check({'static/index.html': linked, 'static/styles.css': css})['status'], 'pass')
        self.assertIn('APPD_MOTION_UNGUARDED', codes(A.check({'static/index.html': linked, 'static/styles.css':
                                                              css.replace('@media (prefers-reduced-motion', '@media (min-width')})))


class TheFileSizeRule(unittest.TestCase):
    def test_the_limit_is_the_one_the_skill_states(self):
        from omni_prod.skills_runtime import CODE_STRUCTURE
        self.assertIn(f'{A.MAX_FILE_LINES} lines or {A.MAX_FILE_CHARS:,} characters', CODE_STRUCTURE.guidance)

    def test_a_file_over_the_limit_is_found_and_one_at_the_limit_is_not(self):
        at_limit = '\n'.join('x = 1' for _ in range(A.MAX_FILE_LINES)) + '\n'
        over = at_limit + 'y = 2\n'
        self.assertEqual(A.check({'app.py': at_limit})['status'], 'pass')
        result = A.check({'app.py': over})
        self.assertEqual((result['status'], [(f['code'], f['where']) for f in result['findings']]),
                         ('fail', [('APPD_FILE_TOO_LARGE', 'app.py')]))
        self.assertIn('601 lines', result['findings'][0]['why'])

    def test_the_character_limit_counts_too(self):
        self.assertEqual(codes(A.check({'app.py': '#' + 'x' * A.MAX_FILE_CHARS + '\n'})), {'APPD_FILE_TOO_LARGE'})

    def test_tests_and_vendored_files_are_not_judged(self):
        big = 'x = 1\n' * 700
        for path in ('tests/test_big.py', 'node_modules/lib/index.js', 'static/vendor/chart.js', 'static/app.min.js'):
            with self.subTest(path=path):
                self.assertEqual(A.check({path: big, 'app.py': 'x = 1\n'})['status'], 'pass')

    def test_a_repository_with_no_source_is_not_run_and_says_so(self):
        result = A.check({'README.md': '# x'})
        self.assertEqual((result['status'], bool(result['reason'])), ('NOT_RUN', True))

    def test_findings_are_bounded(self):
        repo = {f'm{i}.py': 'x = 1\n' * 700 for i in range(A.MAX_FINDINGS + 5)}
        result = A.check(repo)
        self.assertEqual((len(result['findings']), result['findings_omitted']), (A.MAX_FINDINGS, 5))

    def test_an_unknown_code_raises(self):
        with self.assertRaises(ValueError):
            A._finding('APPD_SOMETHING', 'x', 'y')


class TheCheckIsLinearInTheStylesheet(unittest.TestCase):
    """The check runs on every build round inside the worker: a long brace-free or truncated stylesheet must not stall it."""
    LIMIT_SECONDS = 5      # a linear scan of 100k characters takes milliseconds; the quadratic regex took 95 s

    def timed(self, repo):
        alarm = hasattr(signal, 'SIGALRM')        # without it the test still measures, it only cannot cut a stall short

        def too_slow(*_):
            raise AssertionError(f'check() ran over {self.LIMIT_SECONDS} s on a 100k-character stylesheet')
        if alarm:
            old = signal.signal(signal.SIGALRM, too_slow)
            signal.setitimer(signal.ITIMER_REAL, self.LIMIT_SECONDS)
        try:
            started = time.monotonic()
            result = A.check(repo)
            return result, time.monotonic() - started
        finally:
            if alarm:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, old)

    def test_a_brace_free_stylesheet_of_100k_characters_is_checked_fast(self):
        result, seconds = self.timed({'static/index.html': GOOD, 'static/a.css': 'x' * 100_000})
        self.assertLess(seconds, 2)
        self.assertIn(result['status'], ('pass', 'fail'))

    def test_a_truncated_stylesheet_is_checked_fast(self):
        truncated = '.a{color:red}\n' * 50 + '.b{' + 'color:red;' * 10_000
        self.assertGreaterEqual(len(truncated), 100_000)
        self.assertLess(self.timed({'static/index.html': GOOD, 'static/a.css': truncated})[1], 2)

    def test_an_unterminated_comment_is_checked_fast(self):
        self.assertLess(self.timed({'static/index.html': GOOD, 'static/a.css': '/*a' * 34_000})[1], 2)

    def test_a_repeated_unclosed_style_tag_is_checked_fast(self):
        html = '<html><body><main><button>x</button>' + '<style>' * 14_000
        self.assertGreaterEqual(len(html), 98_000)
        self.assertLess(self.timed({'static/index.html': html})[1], 2)

    def test_a_repeated_unclosed_input_tag_is_checked_fast(self):
        html = '<html><body><main><button>x</button>' + '<input ' * 14_000
        self.assertGreaterEqual(len(html), 98_000)
        self.assertLess(self.timed({'static/index.html': html})[1], 2)

    def test_a_long_run_of_spaces_inside_a_colour_function_is_checked_fast(self):
        for opener in ('rgb(0', 'rgba(0 0', 'rgb(255 255'):
            with self.subTest(opener=opener):
                result, seconds = self.timed({'static/index.html': GOOD, 'static/a.css': 'a{color:' + opener + ' ' * 100_000 + 'x}'})
                self.assertLess(seconds, 2)
                self.assertIn(result['status'], ('pass', 'fail'))

    def test_the_neutral_colour_scan_reads_what_the_old_regex_read(self):
        old = re.compile(r'#(?:fff|ffffff|000|000000)\b|\brgba?\(\s*(?:0\s*[, ]\s*0\s*[, ]\s*0|255\s*[, ]\s*255\s*[, ]\s*255)', re.I)
        pieces = ['rgb(', 'RGBA(', '0', '255', ' ', '  ', ',', '\t', '\n', '\u00a0', ', ', '#fff', '#000', '#FFFFFF', 'x', '1', ')']
        rng = random.Random(7)
        for _ in range(20_000):
            value = ''.join(rng.choice(pieces) for _ in range(rng.randint(1, 12)))
            self.assertEqual(A._NEUTRAL.sub('', value), old.sub('', value), repr(value))
        for value in ('rgb(0,0,0)', 'rgba(0 0 0 / .5)', 'rgb( 255 , 255 , 255 )', 'rgb(0\t0 ,0)', 'rgb(0,,0,0)', 'rgb(0\t0\t0)', 'rgb(0 , , 0 0)'):
            self.assertEqual(A._NEUTRAL.sub('', value), old.sub('', value), value)

    def test_an_input_tag_the_scan_cannot_read_is_logged_and_does_not_add_a_finding(self):
        html = '<html><body><main><button>x</button><input name="email" data-x="' + 'a' * 2500   # no ">" within the bound: not read
        with self.assertLogs(A._LOG, level='WARNING') as logged:
            findings = A.markup_findings(html, 'p')
        self.assertIn('APP_DESIGN_INPUT_NOT_READ', logged.output[0])
        self.assertIn('count=1', logged.output[0])
        self.assertEqual(findings, [])
        with self.assertNoLogs(A._LOG, level='WARNING'):
            A.markup_findings('<main><input name="email" type="email"></main>', 'p')

    def test_the_html_scans_read_what_the_regexes_read(self):
        self.assertEqual(A._style_blocks('<style a>x</style ><p><STYLE>y</STYLE><style>z'), ['x', 'y'])
        self.assertEqual(A._style_blocks('<styles>a</style><style>b</style>'), ['b'])
        self.assertEqual([m.group(1) for m in A._INPUT.finditer('<input a="1"><INPUT\nb>')], [' a="1"', '\nb'])
        self.assertTrue(A._BUTTON.search('<input name=x type = "submit">'))
        self.assertFalse(A._BUTTON.search('<input type="text">'))

    def test_the_scans_read_what_the_regexes_read(self):
        self.assertEqual(A._strip_comments('a/* b */c/*/d*/e/* open'), 'ace/* open')
        self.assertEqual(A._blocks('x{a:b} y{c:d} z{ {e:f} }} g}'), [('x', 'a:b'), (' y', 'c:d'), (' ', 'e:f')])


class _Arch:
    def __init__(self, spec=None):
        self.spec = spec

    def create_spec(self, prompt):
        return self.spec or SimpleNamespace(acceptance=(SimpleNamespace(id='A1', text='the app'),), requirements=())


class _Files:
    def __init__(self, files):
        self.files, self.failures = files, []

    def generate(self, spec):
        return parse_patch({'files': [{'path': k, 'content': v} for k, v in self.files.items()]})

    def repair(self, *, spec, repo_summary, failures):
        self.failures.append(failures)
        return parse_patch({'files': [{'path': k, 'content': v} for k, v in self.files.items()]})


class _Sandbox:
    def execute(self, *, repository, spec):
        return ExecutionReport(True, (), 'sandbox ok', tests_executed=3)


def engine(first: dict, repaired: dict, *, prompt: str = APP, mode: str | None = 'block', flag: str = 'all', account=OWNER):
    rep = _Files(repaired)
    e = AutonomousProductEngine(architect=_Arch(), generator=_Files(first), repairer=rep, executor=_Sandbox(),
                                max_repair_rounds=2)
    env = {'OMNI_WEBAPP_QUALITY': flag, **({'OMNI_GATE_APP_DESIGN': mode} if mode else {})}
    with mock.patch.dict(os.environ, env):
        if not mode:
            os.environ.pop('OMNI_GATE_APP_DESIGN', None)
        installed = A.install(e, prompt=prompt, account_id=account)
    return e, rep, installed


class TheGateInTheEngine(unittest.TestCase):
    def test_in_block_a_broken_page_fails_the_round_and_the_repair_fixes_it(self):
        e, rep, installed = engine(page(GENERIC), page(GOOD))
        self.assertEqual(installed, 'block')
        result = e.build(APP)
        self.assertEqual((result.status, result.repair_rounds), ('ready', 1))
        first = {f['acceptance_id']: f['message'] for f in rep.failures[0]}
        self.assertEqual(sorted(k for k in first if k.startswith(A.ACCEPTANCE_PREFIX)),
                         sorted(A.ACCEPTANCE_PREFIX + c for c in A.CODES if c != 'APPD_FILE_TOO_LARGE'))
        self.assertIn('prefers-reduced-motion', first['gate-APP_DESIGN-APPD_MOTION_UNGUARDED'])
        self.assertEqual(A.report(e)['last']['status'], 'pass')

    def test_it_warns_by_default_and_the_evidence_keeps_the_findings(self):
        from omni_prod.skill_units import gate as G
        self.assertIn(A.GATE, G.CALIBRATING)
        e, rep, installed = engine(page(GENERIC), page(GOOD), mode=None)
        self.assertEqual(installed, 'warn')
        result = e.build(APP)
        self.assertEqual((result.status, result.repair_rounds), ('ready', 0))
        ev = A.report(e)
        self.assertEqual((ev['applies'], ev['mode'], ev['last']['status']), (True, 'warn', 'fail'))
        json.dumps(ev)

    def test_off_is_said_and_an_unknown_mode_raises(self):
        e, _, installed = engine(page(GOOD), page(GOOD), mode='off')
        self.assertEqual((installed, A.report(e)['mode'], A.report(e)['last']), ('off', 'off', None))
        with self.assertRaises(ValueError), mock.patch.dict(os.environ, {'OMNI_WEBAPP_QUALITY': 'all', 'OMNI_GATE_APP_DESIGN': 'maybe'}):
            A.install(SimpleNamespace(executor=_Sandbox()), prompt=APP)

    def test_never_on_a_content_only_site_or_a_game(self):
        e, _, installed = engine(page(GENERIC), page(GOOD), prompt=CONTENT_ONLY['prompt'])
        self.assertEqual(installed, 'not_applicable')
        self.assertIsInstance(e.executor, _Sandbox)
        with mock.patch.dict(os.environ, {'OMNI_WEBAPP_QUALITY': 'all'}):
            g = SimpleNamespace(executor=_Sandbox())
            self.assertEqual(A.install(g, prompt=APP, account_id=OWNER, is_game=True), 'not_applicable')
        self.assertEqual(A.report(g)['why'], 'game')

    def test_the_rule_reaches_the_generator_only_of_an_installed_build(self):
        from omni_prod.product_spec import ProductSpec
        spec = ProductSpec.from_dict({'title': 'משימות', 'summary': 'ניהול משימות', 'stack': ['python'],
                                      'requirements': [{'id': 'R1', 'text': 'טבלת משימות'}],
                                      'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'רואים משימות'}]})
        for flag, carried in (('all', True), ('off', False)):
            with self.subTest(flag=flag), mock.patch.dict(os.environ, {'OMNI_WEBAPP_QUALITY': flag}):
                e = SimpleNamespace(executor=_Sandbox(), architect=_Arch(spec))
                A.install(e, prompt=APP, account_id=OWNER)
                self.assertIs(A.carry_rule(e), carried)
                ids = [r.id for r in e.architect.create_spec(APP).requirements]
                self.assertEqual(A.REQUIREMENT in ids, carried)
        twice = A.with_rule(A.with_rule(spec))
        self.assertEqual([r.id for r in twice.requirements].count(A.REQUIREMENT), 1)

    def test_the_rule_names_every_code_it_checks(self):
        for needle in ('var(--', ':hover', ':disabled', 'overflow-x:auto', '<main>', 'prefers-reduced-motion', 'type="email"',
                       'type="tel"', '600 lines', '25,000 characters'):
            self.assertIn(needle, A.RULE)


class TheFlag(unittest.TestCase):
    def mode(self, value, account=None):
        from omni_prod import feature_flags as F
        env = {} if value is None else {'OMNI_WEBAPP_QUALITY': value}
        with mock.patch.dict(os.environ, env):
            if value is None:
                os.environ.pop('OMNI_WEBAPP_QUALITY', None)
            return F.webapp_quality(account)

    def test_off_by_default_owner_only_on_owner_everyone_on_all(self):
        self.assertIs(self.mode(None, OWNER), False)
        self.assertIs(self.mode('off', OWNER), False)
        self.assertIs(self.mode('owner', OWNER), True)
        self.assertIs(self.mode('owner', 'usr_someoneelse'), False)
        self.assertIs(self.mode('owner', None), False)
        self.assertIs(self.mode('all', 'usr_someoneelse'), True)

    def test_a_mistyped_value_raises_and_is_never_read_as_off_or_all(self):
        for bad in ('on', 'true', 'ALLL', 'owner,all'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.mode(bad, OWNER)

    def test_the_game_rollout_still_has_no_such_kind(self):
        from omni_prod import feature_flags as F
        with self.assertRaises(ValueError):
            F.output_rollout_mode('webapp_quality')

    def test_off_installs_nothing(self):
        e, _, installed = engine(page(GENERIC), page(GOOD), flag='off')
        self.assertEqual(installed, 'flag_off')
        self.assertIsInstance(e.executor, _Sandbox)
        self.assertIsNone(A.report(e))

    def test_owner_mode_checks_the_owner_and_leaves_another_account_alone(self):
        _, _, mine = engine(page(GOOD), page(GOOD), flag='owner', account=OWNER)
        _, _, other = engine(page(GOOD), page(GOOD), flag='owner', account='usr_someoneelse')
        self.assertEqual((mine, other), ('block', 'flag_off'))


class TheWorkerRecordsTheGate(unittest.TestCase):
    def harness(self):
        from tests.test_m3_preview_logic import BuildHarness
        h = BuildHarness()
        h.jobs.request['prompt'] = APP
        return h

    def run_build(self, flag):
        env = {'OMNI_SITE_LIBRARY': 'on', **({'OMNI_WEBAPP_QUALITY': flag} if flag else {})}
        with mock.patch.dict(os.environ, env):
            if not flag:
                os.environ.pop('OMNI_WEBAPP_QUALITY', None)
            os.environ.pop('OMNI_GATE_APP_DESIGN', None)
            h = self.harness()
            self.assertEqual(h.run(), 'ready')
            return h

    def test_flag_off_leaves_the_evidence_and_the_chain_as_they_were(self):
        h = self.run_build(None)
        self.assertNotIn('app_design', h.final['evidence_json'])
        self.assertNotIn('AppDesignArchitect', type(h.engine.core.architect).__name__)

    def test_flag_all_records_the_decision_and_carries_the_rule(self):
        h = self.run_build('all')
        ev = h.final['evidence_json']['app_design']
        self.assertEqual((ev['applies'], ev['why'], ev['mode'], ev['rule_carried']), (True, 'not_content_only', 'warn', True))

    def test_the_worker_installs_it_before_the_build(self):
        from omni_prod import worker_tasks
        src = worker_build_source()
        self.assertLess(src.index('install_app_design(engine'), src.index('engine.build(build_prompt)'))
        self.assertLess(src.index('carry_app_design_rule(engine)'), src.index('engine.build(build_prompt)'))
        self.assertIn("evidence['app_design'] = _app_design", inspect.getsource(worker_tasks))

    def test_the_worker_host_passes_the_flag_and_turns_it_on_for_the_owner_only(self):
        compose = (ROOT / 'infra' / 'worker-host' / 'docker-compose.yml').read_text(encoding='utf-8')
        self.assertIn('OMNI_WEBAPP_QUALITY: ${OMNI_WEBAPP_QUALITY:-off}', compose)           # unset on the host = the code default
        script = (ROOT / 'infra' / 'worker-host' / 'write-env.sh').read_text(encoding='utf-8')
        self.assertIn('echo "OMNI_WEBAPP_QUALITY=owner" >> .env', script)                  # the owner, 2026-12-15
        self.assertNotIn('OMNI_WEBAPP_QUALITY=all', script)

    def test_a_value_from_worker_env_or_a_secret_wins_over_the_default_owner(self):
        from tests.test_write_env_dedicated_secrets import run, values
        for label, kwargs, expected in (('nothing set', {}, ['owner']),
                                        ('WORKER_ENV off', {'OMNI_WEBAPP_QUALITY': 'off'}, ['off']),
                                        ('override all', {'overrides': 'OMNI_WEBAPP_QUALITY=all'}, ['all'])):
            with self.subTest(label):
                code, out, dotenv = run(**kwargs)
                self.assertEqual(code, 0, out)
                self.assertEqual(values(dotenv, 'OMNI_WEBAPP_QUALITY'), expected)    # exactly one line: never two


if __name__ == '__main__':
    unittest.main()
