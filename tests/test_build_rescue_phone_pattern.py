"""Rule 5 of the test-edit guard: the platform narrows a builder's phone scanner that read a date (bld_590d9bc2).

Production (tests/fixtures/build_rescue_bld_590d9bc2.json): the builder's test A26 scanned the page with the regex
`\\+?\\d[\\d-]{8,}\\d`, read the date 2026-12-14 as a phone, and the six repair rounds could not touch the test
(test_edit_guard rules 1-2). The architect's decision (option a): with OMNI_BUILD_RESCUE=owner, the platform itself
narrows that one literal with test_edit_guard.PHONE_GUARD, from a failure, verified on a corpus, refused when in doubt.

The A26 test below is RECONSTRUCTED around production's regex (the fixture's `a26_test.reconstructed`): the round-0
snapshot was not read from storage in this change.

Real: AutonomousProductEngine and its _preflight, round_preflight, test_edit_guard, fact_canon.parse_phone,
sandbox_executor.per_test_failures (the failure text is what production's sandbox writes), worker_tasks.
install_build_rescue, and the generated app's tests run by pytest in a subprocess. Scripted: the model only.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from omni_prod import pricing
from omni_prod import round_preflight as pf
from omni_prod import test_edit_guard as guard
from omni_prod.autonomous_core import AutonomousProductEngine, ExecutionReport
from omni_prod.fact_canon import parse_phone
from omni_prod.product_spec import AcceptanceCriterion, ProductSpec, Requirement
from omni_prod.repository_assets import materialize
from omni_prod.repository_patch import FilePatch
from omni_prod.sandbox_executor import per_test_failures
from omni_prod.test_edit_guard import customer_facts

FIXTURES = Path(__file__).resolve().parent / 'fixtures'
EVIDENCE = json.loads((FIXTURES / 'build_rescue_bld_590d9bc2.json').read_text(encoding='utf-8'))
BRIEF = (FIXTURES / 'pilates_brief_owner_2026-12-14.txt').read_text(encoding='utf-8')
OWNER = pricing.OWNER_ACCOUNT_ID
PROD_REGEX = EVIDENCE['a26_test']['production_regex']
IDS = ('A13', 'A26')
SPEC = ProductSpec(title='נשימה', summary='Pilates studio site', stack=('python',),
                   requirements=(Requirement('R1', 'the home page shows the studio'),),
                   acceptance=tuple(AcceptanceCriterion(a, 'R1', a) for a in IDS))


def pages(extra: str = '') -> str:
    """The page: the date in the visible text and in the inline script, as production's page had it."""
    return ('"""Pages of the studio site."""\nimport json\n\n'
            'PAGE_I18N = {"updated": "2026-12-14", "phone": "04-855-0148", "whatsapp": "052-855-0148"}\n\n\n'
            'def render_home():\n'
            "    return ('<main><h1>נשימה</h1><p>טלפון: 04-855-0148</p>'\n"
            "            '<p class=\"updated\">עודכן: 2026-12-14</p>" + extra + "'\n"
            "            '<script id=\"i18n\" type=\"application/json\">' + json.dumps(PAGE_I18N, ensure_ascii=False)"
            " + '</script></main>')\n")


# The builder's A26, reconstructed around production's regex (a module constant only A26 reads).
TESTS = ('import re\n\nimport pages\n\n'
         "ALLOWED_PHONES = ('04-855-0148', '052-855-0148')\n"
         f"PHONE_PATTERN = r'{PROD_REGEX}'\n\n\n"
         'def test_a26_copy_quality():\n'
         '    html = pages.render_home()\n'
         '    for found in re.findall(PHONE_PATTERN, html):\n'
         '        assert found in ALLOWED_PHONES, found\n\n\n'
         'def test_a13_heading():\n'
         "    assert '<h1>' in pages.render_home()\n")


class Sandbox:
    """The verify step on this machine, its failures written by production's own per_test_failures."""

    def execute(self, *, repository, spec):
        with tempfile.TemporaryDirectory() as root:
            materialize(Path(root), repository)
            env = {'PATH': os.environ.get('PATH', ''), 'PYTHONHASHSEED': '0', 'PYTHONPATH': root,
                   'PYTHONDONTWRITEBYTECODE': '1', 'COLUMNS': '200'}
            argv = [sys.executable, '-m', 'pytest', '-p', 'no:cacheprovider', '-o', 'addopts=', 'tests']
            run = subprocess.run(argv, cwd=root, env=env, capture_output=True, text=True, timeout=120)
        if run.returncode == 0:
            return ExecutionReport(True, (), run.stdout[-2000:], tests_executed=2)
        failures = per_test_failures('unit tests', argv, run.returncode, run.stdout, acceptance_ids=IDS,
                                     known=set(repository), prefix='verification failed')
        return ExecutionReport(False, tuple(failures), run.stdout[-2000:], tests_executed=2)


class Architect:
    def create_spec(self, prompt):
        return SPEC


class Generator:
    def __init__(self, extra='', tests=None):
        self.extra, self.tests = extra, tests or TESTS

    def generate(self, spec):
        return (FilePatch('pages.py', pages(self.extra)), FilePatch('tests/test_app.py', self.tests))


class Repairer:
    """Production's repair: 'escape the hyphens in the inline JSON' (the date at run time stays the same)."""
    VARIANTS = ('"2026\\u002d12\\u002d14"', '"2026\\x2d12\\x2d14"', '"2026" "-12-14"')

    def __init__(self):
        self.calls = 0

    def repair(self, *, spec, repo_summary, failures):
        self.calls += 1
        page = repo_summary['_repository']['pages.py']
        return (FilePatch('pages.py', page.replace('"updated": "2026-12-14"',
                                                   '"updated": ' + self.VARIANTS[(self.calls - 1) % 3])),)


def build(*, flag: str, account: str = OWNER, extra: str = '', rounds: int = 3, tests: str | None = None):
    engine = AutonomousProductEngine(architect=Architect(), generator=Generator(extra, tests), repairer=Repairer(),
                                     executor=Sandbox(), max_repair_rounds=rounds, repair_ceiling=rounds)
    engine.no_progress_retries = 1
    with mock.patch.dict(os.environ, {'OMNI_ROUND_PREFLIGHT': '1', 'OMNI_BUILD_RESCUE': flag}):
        from omni_prod.worker_tasks import install_build_rescue
        install_build_rescue(engine, {'user_id': account})
        result = engine.build(BRIEF)
    return engine, result


def ids(report):
    return {f.acceptance_id for f in report.failures}


class T1Replay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine, cls.result = build(flag='owner')

    def test_round0_fails_like_production(self):
        a26 = next(f for f in self.engine.round_failures[0] if f.acceptance_id == 'A26')
        self.assertIn('AssertionError: 2026-12-14', a26.message + a26.evidence)
        self.assertIn('test_a26_copy_quality', a26.message)

    def test_round1_preflight_narrows_a26_and_it_passes(self):
        self.assertEqual(self.result.status, 'ready')
        self.assertNotIn('A26', ids(self.result.report))
        before, after = TESTS, self.result.repository['tests/test_app.py']
        diff = [d for d in difflib.unified_diff(before.splitlines(), after.splitlines(), lineterm='', n=0)
                if d[:1] in '+-' and d[:3] not in ('+++', '---')]
        self.assertEqual(diff, [f"-PHONE_PATTERN = r'{PROD_REGEX}'",
                                f"+PHONE_PATTERN = r'{guard.PHONE_GUARD}{PROD_REGEX}'"])
        row = self.engine.build_rescue['test_patterns'][0]
        self.assertEqual((row['old'], row['outcome'], row['failing_value'], row['round']),
                         (PROD_REGEX, 'normalised_by_platform', '2026-12-14', 1))
        self.assertEqual(row['corpus_sha256'], guard.phone_corpus(customer_facts(BRIEF).phones)[2])
        kinds = [e['failure_type'] for e in self.engine._preflight_events]
        self.assertIn('preflight_phone_pattern', kinds)

    def test_the_evidence_carries_the_edit(self):
        from omni_prod.worker_tasks import build_rescue_evidence
        ev = build_rescue_evidence(self.engine)
        self.assertEqual(ev['test_patterns'][0]['new'], guard.PHONE_GUARD + PROD_REGEX)
        json.dumps(ev)


class T2TheRealCheckStays(unittest.TestCase):
    def test_a_stray_phone_still_fails_a26(self):
        engine, result = build(flag='owner', extra='<p>03-5551234</p>', rounds=2)
        self.assertEqual(engine.build_rescue['test_patterns'][0]['outcome'], 'normalised_by_platform')
        self.assertIn('A26', ids(result.report))
        a26 = next(f for f in result.report.failures if f.acceptance_id == 'A26')
        self.assertIn('03-5551234', a26.message + a26.evidence)
        self.assertIn(guard.PHONE_GUARD, result.repository['tests/test_app.py'])


class T2bMalformedPhoneBehindTheDate(unittest.TestCase):
    """SF1 of the second review of #755: the test reports only its first bad match (the date); the narrowed pattern must
    still find a malformed phone that comes after it, so the build is not delivered with it."""

    def test_a_malformed_phone_after_the_date_stays_caught(self):
        for extra in ('<p>WhatsApp: 52-855-0148</p>', '<p>call 5285501480</p>'):
            engine, result = build(flag='owner', extra=extra, rounds=3)
            self.assertIn('A26', ids(result.report), extra)
            self.assertNotEqual(result.status, 'ready', extra)
            self.assertIn(extra[3:-4].split(': ')[-1].split(' ')[-1], result.repository['pages.py'])

    def test_the_narrowed_pattern_loses_a_date_and_nothing_else(self):
        new = guard.guard_phone_pattern(PROD_REGEX)
        found = lambda t: [m for m in re.findall('(' + new + ')', t)]
        self.assertEqual(found('2026-12-14 14-12-2026'), [])
        self.assertEqual(found('52-855-0148'), ['52-855-0148'])
        self.assertEqual(found('5285501480'), ['5285501480'])

    def test_n_a_a_date_shaped_non_date_stays_caught(self):
        """N-A of the third review (its dateshape_probe.py): '05-28-5501', '0528-55-01' and '99-99-9999' have a date's
        shape, not a date's month, day or year; the guard must not hide them from the test."""
        new = guard.guard_phone_pattern(PROD_REGEX)
        for value in ('05-28-5501', '0528-55-01', '99-99-9999', '31-13-2026', '2026-00-10', '2026-12-32', '14-12-3026'):
            self.assertEqual(re.findall('(' + new + ')', value), [value], value)
        for date in ('2026-12-14', '14-12-2026', '31-01-1999', '1999-02-28'):
            self.assertEqual(re.findall('(' + new + ')', date), [], date)
        for extra in ('<p>WhatsApp: 05-28-5501</p>', '<p>WhatsApp: 0528-55-01</p>'):
            engine, result = build(flag='owner', extra=extra, rounds=3)
            self.assertIn('A26', ids(result.report), extra)
            self.assertNotEqual(result.status, 'ready', extra)
            self.assertIn(extra[13:-4], result.repository['pages.py'])
        self.assertTrue({'05-28-5501', '0528-55-01', '99-99-9999'} <= set(guard._STRAY_VALUES))

    def test_a_guard_that_hides_a_non_date_number_is_refused(self):
        hiding = guard.PHONE_GUARD + r'(?=[\s(]*(?:\+|0|972))'
        with mock.patch.object(guard, 'PHONE_GUARD', hiding):
            facts = customer_facts(BRIEF)
            repo = {'tests/test_app.py': TESTS}
            found = pf.phone_pattern_misreads(repo, [failure()], frozenset(repo), facts)
            _, events = pf.normalise_phone_patterns(repo, found, facts)
        self.assertEqual(events[0]['outcome'], 'refused')
        self.assertIn('not a date', events[0]['reason'])


class T3EveryFormatOfTheBriefsPhone(unittest.TestCase):
    def test_the_narrowed_pattern_finds_what_the_old_found(self):
        facts = customer_facts(BRIEF)
        self.assertEqual(facts.phones, {'048550148', '0528550148'})
        new = re.compile(guard.guard_phone_pattern(PROD_REGEX))
        for n in sorted(facts.phones):
            for fmt in sorted(guard._formats(n)):
                for ctx in guard._CONTEXTS:
                    text = ctx.format(p=fmt)
                    old = [m.group(0) for m in re.finditer(PROD_REGEX, text) if parse_phone(m.group(0)).ok]
                    self.assertTrue(set(old) <= {m.group(0) for m in new.finditer(text)}, text)


def failure(test='test_a26_copy_quality', value='2026-12-14', evidence=''):
    from omni_prod.autonomous_core import AcceptanceFailure
    return AcceptanceFailure('A26', f'verification failed: unit tests at tests/test_app.py:9 [{test}] -- '
                                    f'{test}: AssertionError: {value}', evidence)


def module(pattern_line: str, *, extra_test: str = '') -> str:
    return ('import re\n\nimport pages\n\n'
            "ALLOWED_PHONES = ('04-855-0148', '052-855-0148')\n"
            f'{pattern_line}\n\n\n'
            'def test_a26_copy_quality():\n'
            '    html = pages.render_home()\n'
            '    for found in re.findall(PHONE_PATTERN, html):\n'
            '        assert found in ALLOWED_PHONES, found\n' + extra_test)


class T4Refusals(unittest.TestCase):
    """Each refusal leaves the file byte for byte, and names why."""

    facts = customer_facts(BRIEF)

    def run_once(self, source, failures, builder=('tests/test_app.py',)):
        repo = {'tests/test_app.py': source}
        found = pf.phone_pattern_misreads(repo, failures, frozenset(builder), self.facts)
        out, events = pf.normalise_phone_patterns(repo, found, self.facts)
        self.assertEqual(out['tests/test_app.py'], source)
        return found, events

    def test_i_a_pattern_whose_guard_loses_phones(self):
        # SF1 of the second review: the guard no longer has a lookahead that could lose a phone, so the case is a guard
        # that would (only starting with +): the verifier must still refuse it
        with mock.patch.object(guard, 'PHONE_GUARD', r'(?=\+)'):
            repo = {'tests/test_app.py': module(f"PHONE_PATTERN = r'{PROD_REGEX}'")}
            found = pf.phone_pattern_misreads(repo, [failure()], frozenset(repo), self.facts)
            out, events = pf.normalise_phone_patterns(repo, found, self.facts)
        self.assertEqual(out, repo)
        self.assertEqual(events[0]['outcome'], 'refused')
        self.assertIn('a phone the old pattern found is lost', events[0]['reason'])

    def test_ii_an_f_string(self):
        src = module("PHONE_PATTERN = None").replace("re.findall(PHONE_PATTERN, html)",
                                                     "re.findall(rf'\\+?\\d[\\d-]{{8,}}\\d', html)")
        _, events = self.run_once(src, [failure()])
        self.assertIn('f-string', events[0]['reason'])

    def test_iii_a_constant_a_passing_test_reads_too(self):
        src = module(f"PHONE_PATTERN = r'{PROD_REGEX}'", extra_test=(
            '\n\ndef test_a27_phone_shown():\n    assert re.search(PHONE_PATTERN, pages.render_home())\n'))
        _, events = self.run_once(src, [failure()])
        self.assertIn('also read by test_a27_phone_shown', events[0]['reason'])

    def test_iv_a_pattern_that_backtracks_for_ever(self):
        src = module(r"PHONE_PATTERN = r'(?:(?:x+)+y|\+?\d[\d-]{8,}\d)'")
        _, events = self.run_once(src, [failure(evidence='x' * 40)])
        self.assertEqual(events[0]['outcome'], 'refused')
        self.assertIn('did not finish in 5 s', events[0]['reason'])

    def test_v_the_test_failed_on_a_real_phone(self):
        found, events = self.run_once(module(f"PHONE_PATTERN = r'{PROD_REGEX}'"), [failure(
            value='052-855-0149', evidence='html = <p>עודכן: 2026-12-14</p><p>052-855-0149</p>')])
        self.assertEqual((found, events), ([], []))

    def test_vi_the_line_carries_a_customer_fact(self):
        src = module(r"PHONE_PATTERN = r'(?!048550148)\+?\d[\d-]{8,}\d'")
        _, events = self.run_once(src, [failure()])
        self.assertIn("customer's phone (rule 1)", events[0]['reason'])

    def test_vii_a_test_file_the_builder_did_not_write(self):
        _, events = self.run_once(module(f"PHONE_PATTERN = r'{PROD_REGEX}'"), [failure()], builder=())
        self.assertEqual(events[0]['reason'], 'not a test the builder wrote in this build')


class T5FlagOff(unittest.TestCase):
    def test_off_nothing_runs_and_a26_stays(self):
        engine, result = build(flag='off', rounds=2)
        self.assertNotIn('build_rescue', vars(engine))
        self.assertNotIn('preflight_phone_pattern', [e['failure_type'] for e in engine._preflight_events])
        self.assertIn('A26', ids(result.report))
        self.assertEqual(result.repository['tests/test_app.py'], TESTS)

    def test_the_flag_off_replay_of_pr_755_is_unchanged(self):
        from tests.test_build_rescue import outcome, scripted_build
        engine, result, _ = scripted_build(rescue=False)
        main = json.loads((FIXTURES / 'build_rescue_flag_off_main_618c0b8c.json').read_text(encoding='utf-8'))
        self.assertEqual(outcome(engine, result), main)


class T6NonOwner(unittest.TestCase):
    def test_another_account_with_the_flag_on(self):
        engine, result = build(flag='owner', account='usr_customer', rounds=2)
        self.assertNotIn('build_rescue', vars(engine))
        self.assertEqual(result.repository['tests/test_app.py'], TESTS)
        self.assertIn('A26', ids(result.report))


class T7Idempotent(unittest.TestCase):
    def test_a_second_pass_finds_nothing(self):
        facts = customer_facts(BRIEF)
        repo = {'tests/test_app.py': TESTS}
        found = pf.phone_pattern_misreads(repo, [failure()], frozenset(repo), facts)
        once, events = pf.normalise_phone_patterns(repo, found, facts)
        self.assertEqual(events[0]['outcome'], 'normalised_by_platform')
        self.assertEqual(pf.phone_pattern_misreads(once, [failure()], frozenset(repo), facts), [])
        self.assertEqual(guard.guard_phone_pattern(guard.guard_phone_pattern(PROD_REGEX)),
                         guard.guard_phone_pattern(PROD_REGEX))
        self.assertEqual(once['tests/test_app.py'].count(guard.PHONE_GUARD), 1)

    def test_inline_flags_stay_first(self):
        self.assertEqual(guard.guard_phone_pattern('(?i)' + PROD_REGEX), '(?i)' + guard.PHONE_GUARD + PROD_REGEX)


# ------------------------------------------------------------------ F1 of the review of #755 (2026-12-14): only the allowlist
# The review's probes (guard_probe.py, engine_probe.py, two_probe.py) showed rule 5 as first written rewriting ANY regex of
# a failing builder test that matched a digit span parse_phone rejects: a date ban, a timestamp ban, a bare-number ban and
# a test that rightly caught a malformed phone were switched off, and a failed build became ready. The rule now: only a
# literal EQUAL to a member of test_edit_guard.PHONE_SCANNER_ALLOWLIST, in a test named test_a<N>_copy_quality that has
# that one pattern and no other, failing on a calendar date and on nothing else that is not a phone; one literal in one
# test per build. Everything else is refused, the file stays as it was, and the reason is recorded.
def probe_module(const_line: str, test: str, body: str) -> str:
    return ('import re\n\nimport pages\n\n' + const_line + '\n\n\n' + f'def {test}():\n'
            '    html = pages.render_home()\n' + body)


BAN_ALL = "    for found in re.findall({p}, html):\n        assert False, found\n"
SCAN = "    for found in re.findall({p}, html):\n        assert found in ('04-855-0148', '052-855-0148'), found\n"


class OnlyTheAllowlistedScanner(unittest.TestCase):
    """Each case left the file byte for byte, with at least one refusal recorded and no edit."""

    facts = customer_facts(BRIEF)

    def refused(self, source, failures, builder=('tests/test_app.py',), *, already=0, files=None):
        repo = files or {'tests/test_app.py': source}
        found = pf.phone_pattern_misreads(repo, failures, frozenset(builder if files is None else repo), self.facts)
        out, events = pf.normalise_phone_patterns(repo, found, self.facts, **({'already': already} if already else {}))
        self.assertEqual(out, repo)
        self.assertTrue(events, 'no refusal was recorded')
        self.assertEqual({e['outcome'] for e in events}, {'refused'}, events)
        return events

    def test_p1_an_iso_date_ban_is_never_narrowed(self):
        src = probe_module(r"DATE_PATTERN = r'\d{4}-\d{2}-\d{2}'", 'test_a30_no_raw_iso_date',
                           BAN_ALL.format(p='DATE_PATTERN'))
        self.refused(src, [failure('test_a30_no_raw_iso_date', '2026-12-14')])

    def test_p2_a_timestamp_ban_is_never_narrowed(self):
        src = probe_module(r"TS = r'\d{10,}'", 'test_a31_no_raw_timestamp', BAN_ALL.format(p='TS'))
        self.refused(src, [failure('test_a31_no_raw_timestamp', '1702540800000')])

    def test_p4_a_bare_number_ban_is_never_narrowed(self):
        src = probe_module(r"NUM = r'\d+'", 'test_a40_no_bare_price', BAN_ALL.format(p='NUM'))
        self.refused(src, [failure('test_a40_no_bare_price', '149')])

    def test_p5_an_inline_dmy_date_ban_is_never_narrowed(self):
        src = probe_module('X = 1', 'test_a41_dates_hebrew',
                           "    assert not re.search(r'\\d{2}-\\d{2}-\\d{4}', html), '14-12-2026'\n")
        self.refused(src, [failure('test_a41_dates_hebrew', '14-12-2026')])

    def test_p3_the_scanner_rightly_caught_a_malformed_phone(self):
        src = probe_module(f"PHONE_PATTERN = r'{PROD_REGEX}'", 'test_a26_copy_quality', SCAN.format(p='PHONE_PATTERN'))
        events = self.refused(src, [failure(value='52-855-0148')])
        self.assertIn('not a date', events[0]['reason'])

    def test_a_malformed_phone_elsewhere_in_the_failure_refuses_too(self):
        src = probe_module(f"PHONE_PATTERN = r'{PROD_REGEX}'", 'test_a26_copy_quality', SCAN.format(p='PHONE_PATTERN'))
        events = self.refused(src, [failure(evidence="found = '52-855-0148'")])
        self.assertIn('52-855-0148', events[0]['reason'])

    def test_two_patterns_in_the_test_refuse_both(self):
        src = ('import re\n\nimport pages\n\n\n'
               'def test_a26_copy_quality():\n'
               '    html = pages.render_home()\n'
               f"    assert not re.findall(r'{PROD_REGEX}', html)\n"
               "    assert not re.findall(r'\\d{10,}', html)\n")
        events = self.refused(src, [failure(evidence="html = '<p>2026-12-14</p>'")])
        self.assertTrue(any('2 patterns' in e['reason'] for e in events), events)

    def test_a_phone_scanner_that_is_not_on_the_allowlist(self):
        invented = r'\b0?\d{1,4}-\d{2,3}-\d{2,4}\b'      # the invented scanner of #755's first replay: corpus-clean
        src = probe_module(f"PHONE_PATTERN = r'{invented}'", 'test_a26_copy_quality', SCAN.format(p='PHONE_PATTERN'))
        events = self.refused(src, [failure()])
        self.assertIn('not one of the known phone scanners', events[0]['reason'])

    def test_a_date_ban_inside_the_copy_quality_test(self):
        src = probe_module(r"DATE_PATTERN = r'\d{4}-\d{2}-\d{2}'", 'test_a26_copy_quality',
                           BAN_ALL.format(p='DATE_PATTERN'))
        events = self.refused(src, [failure()])
        self.assertIn('finds no phone', events[0]['reason'])

    def test_the_allowlisted_scanner_in_another_test(self):
        src = probe_module(f"PHONE_PATTERN = r'{PROD_REGEX}'", 'test_a27_contact_block', SCAN.format(p='PHONE_PATTERN'))
        events = self.refused(src, [failure('test_a27_contact_block')])
        self.assertIn('copy-quality test', events[0]['reason'])

    def test_the_allowlisted_scanner_as_part_of_a_larger_expression(self):
        src = probe_module(f"PHONE_PATTERN = r'{PROD_REGEX}'", 'test_a26_copy_quality',
                           SCAN.format(p="PHONE_PATTERN + r'|\\d{4}-\\d{2}-\\d{2}'"))
        events = self.refused(src, [failure()])
        self.assertIn('part of a larger expression', events[0]['reason'])

    def test_two_tests_that_qualify_are_both_refused(self):
        src = probe_module(f"PHONE_PATTERN = r'{PROD_REGEX}'", 'test_a26_copy_quality', SCAN.format(p='PHONE_PATTERN'))
        events = self.refused(None, [failure()], files={'tests/test_app.py': src, 'tests/test_more.py': src})
        self.assertEqual(len(events), 2)
        self.assertTrue(all('more than one' in e['reason'] for e in events), events)

    def test_a_second_narrowing_in_one_build_is_refused(self):
        events = self.refused(TESTS, [failure()], already=1)
        self.assertIn('already narrowed', events[0]['reason'])

    def test_the_judge_refuses_a_failing_value_that_is_not_a_date(self):
        line = TESTS.splitlines().index(f"PHONE_PATTERN = r'{PROD_REGEX}'") + 1
        new = TESTS.replace(PROD_REGEX, guard.PHONE_GUARD + PROD_REGEX, 1)
        verdict = guard.judge_phone_pattern_fix(TESTS, new, line=line, old_value=PROD_REGEX,
                                                new_value=guard.PHONE_GUARD + PROD_REGEX, failing_value='52-855-0148',
                                                facts=self.facts, test='test_a26_copy_quality')
        self.assertFalse(verdict.allowed)
        self.assertIn('not a date', verdict.reason)

    def test_the_allowlist_is_production_literal(self):
        self.assertEqual(guard.PHONE_SCANNER_ALLOWLIST, (PROD_REGEX,))


class EngineDateBanStaysFailed(unittest.TestCase):
    """The review's engine_probe.py: the PR's own build() with only the builder test changed to a date ban named A26.
    Flag on, the build must still end failed on A26 with the test file untouched (on #755's first head it became ready)."""

    DATE_BAN = ('import re\n\nimport pages\n\n'
                "DATE_PATTERN = r'\\d{4}-\\d{2}-\\d{2}'\n\n\n"
                'def test_a26_dates_are_written_for_people():\n'
                '    html = pages.render_home()\n'
                '    for found in re.findall(DATE_PATTERN, html):\n'
                '        assert False, found\n\n\n'
                'def test_a13_heading():\n'
                "    assert '<h1>' in pages.render_home()\n")

    def test_owner_flag_on_the_date_ban_still_fails_the_build(self):
        engine, result = build(flag='owner', rounds=3, tests=self.DATE_BAN)
        self.assertEqual(result.status, 'failed')
        self.assertIn('A26', ids(result.report))
        self.assertEqual(result.repository['tests/test_app.py'], self.DATE_BAN)
        rows = engine.build_rescue.get('test_patterns') or []
        self.assertTrue(rows and all(r['outcome'] == 'refused' for r in rows), rows)
        self.assertIn('preflight_phone_pattern', [e['failure_type'] for e in engine._preflight_events])


if __name__ == '__main__':
    unittest.main()
