"""M2 of docs/design/project-memory.md, the part that needs no database: the OMNI_PROJECT_MEMORY flag, `fix_marks`, what
`record` stores (never the text), the unbound-request rule, and the privacy of the modification path's log.

The worker functions are the real ones (`_run_modification_job`, `_run_live_build_job` through the harnesses of
tests/test_m4_worker.py and tests/test_m3_preview_logic.py); the key binding on real tables is
tests/test_project_memory_m2_pg.py.
"""
from __future__ import annotations

import json
import logging
import os
import unittest
from unittest import mock

from omni_prod import worker_tasks
from omni_prod.conversation import memory as M
from omni_prod.models import BuildStatus
from omni_prod.repository_patch import parse_patch
from tests.test_m4_worker import ModHarness
from tests.test_m3_preview_logic import BuildHarness

TEXT_FIELDS = {'sha256', 'chars', 'sections', 'missing'}



# #836: record and inject apply to the owner's account only (memory.effective_project_memory_mode). These tests exercise the
# M2 behaviour of a mode that IS on, so they run as the owner; the gating itself is tested on the real check in
# tests/test_project_memory_scope.py.
_OWNER_PATCH = None


def setUpModule():
    global _OWNER_PATCH
    from unittest import mock as _mock
    _OWNER_PATCH = _mock.patch('omni_prod.conversation.memory._is_owner', return_value=True)
    _OWNER_PATCH.start()


def tearDownModule():
    _OWNER_PATCH.stop()

class CountingPool:
    """A pool that is never supposed to be asked; counts the asks (a statement is a connection)."""

    def __init__(self):
        self.asked = 0

    def connection(self):
        self.asked += 1
        raise RuntimeError('the database was asked')


class FlagTests(unittest.TestCase):
    def test_unset_and_empty_are_off(self):
        self.assertEqual(M.project_memory_mode({}), 'off')
        self.assertEqual(M.project_memory_mode({'OMNI_PROJECT_MEMORY': ''}), 'off')
        self.assertEqual(M.project_memory_mode({'OMNI_PROJECT_MEMORY': '  '}), 'off')

    def test_the_three_values_parse(self):
        for value in ('off', 'record', 'inject'):
            self.assertEqual(M.project_memory_mode({'OMNI_PROJECT_MEMORY': value}), value)

    def test_unknown_value_raises(self):
        for value in ('on', 'true', '1', 'recordd', 'injectt', 'all'):
            with self.assertRaises(ValueError, msg=value):
                M.project_memory_mode({'OMNI_PROJECT_MEMORY': value})

    def test_reads_the_process_environment_by_default(self):
        with mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': 'record'}):
            self.assertEqual(M.project_memory_mode(), 'record')
        with mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': 'bogus'}):
            with self.assertRaises(ValueError):
                M.project_memory_mode()

    def test_inject_behaves_like_record_until_m3(self):
        keys = dict(subject='x', internal_key='tenant_k', public_id=None, contract_id=None)
        self.assertEqual(worker_tasks._project_memory_evidence('inject', CountingPool(), **keys),
                         worker_tasks._project_memory_evidence('record', CountingPool(), **keys))
        change = dict(modification_id='mod_1', source_repository={}, candidate_repository={'a.html': '<p>a new line here</p>'},
                      spec=SPEC_OBJ, acceptance_ids=())
        self.assertEqual(worker_tasks._modification_fix_marks_evidence('inject', **change),
                         worker_tasks._modification_fix_marks_evidence('record', **change))


class OffAndUnboundTests(unittest.TestCase):
    def test_off_reads_nothing(self):
        pool = CountingPool()
        out = worker_tasks._project_memory_evidence('off', pool, subject='b1', internal_key='tenant_k', public_id='prj_p',
                                                    contract_id='bc_1')
        self.assertEqual(out, {})
        out = worker_tasks._project_memory_evidence('off', pool, subject='m1', internal_key='tenant_k', version_id='v1')
        self.assertEqual(out, {})
        self.assertEqual(pool.asked, 0)

    def test_off_writes_no_fix_marks(self):
        self.assertEqual(worker_tasks._modification_fix_marks_evidence(
            'off', modification_id='m', source_repository={}, candidate_repository={'a.html': '<p>a new line here</p>'},
            spec=SPEC_OBJ, acceptance_ids=('A1',)), {})

    def test_an_unbound_request_has_no_digest_text_and_no_read(self):
        pool = CountingPool()
        with mock.patch.object(M, 'approved_brand', side_effect=AssertionError('brand of a guessed key')):
            out = M.record_evidence(pool, internal_key='tenant_k', public_id=None, contract_id=None)
            no_contract = M.record_evidence(pool, internal_key='tenant_k', public_id='prj_p', contract_id=None)
        self.assertEqual(out['missing'], ['no_public_project', 'no_build_contract'])
        self.assertEqual(no_contract['missing'], ['no_build_contract'])
        self.assertEqual((out['chars'], out['sections']), (0, {}))
        import hashlib
        self.assertEqual(out['sha256'], hashlib.sha256(b'').hexdigest())
        self.assertEqual(pool.asked, 0)

    def test_record_stores_the_sha_and_never_the_text(self):
        snapshot = {'modifications': [{'modification_id': 'm1', 'followup': 'make the header navy', 'classification': 'c',
                                       'status': 'ACCEPTED', 'reason': None, 'promoted_version_id': None, 'at': 'x'}],
                    'failures': [], 'brand': {'brief_revision': 1, 'fields': {'color': {'value': 'navy and gold', 'source': 'answer'}},
                                              'logo_kit_sha256': [], 'attachments': []}}
        with mock.patch.object(M, 'modifications', return_value=snapshot['modifications']), \
                mock.patch.object(M, 'failures', return_value=[]), \
                mock.patch.object(M, 'approved_brand', return_value=snapshot['brand']) as brand:
            out = M.record_evidence(object(), internal_key='tenant_k', public_id='prj_p', contract_id='bc_1')
        self.assertEqual(set(out), TEXT_FIELDS)
        self.assertEqual(out['sha256'], M.digest(snapshot)['sha256'])
        self.assertGreater(out['chars'], 0)
        for fragment in ('make the header navy', 'navy and gold'):
            self.assertNotIn(fragment, json.dumps(out))
        brand.assert_called_once_with(mock.ANY, 'prj_p', contract_id='bc_1')

    def test_a_failure_is_recorded_by_class_name_and_does_not_raise(self):
        with mock.patch.object(M, 'modifications', side_effect=KeyError('customer text')):
            out = M.record_evidence(object(), internal_key='tenant_k', public_id='prj_p', contract_id='bc_1')
        self.assertEqual(out, {'error': 'KeyError', 'missing': list(M.MEMORY_SECTIONS)})


class _Spec:
    class _A:
        def __init__(self, id, text):
            self.id, self.text = id, text
    acceptance = (_A('A1', 'home shows todo list'), _A('A2', 'second criterion'))


SPEC_OBJ = _Spec()


class FixMarksTests(unittest.TestCase):
    def test_only_added_lines_per_file(self):
        source = {'index.html': '<h1>Welcome to the shop</h1>\n<p>old line that stays here</p>\n',
                  'style.css': 'body { color: navy; }\n'}
        candidate = {'index.html': '<h1>Welcome to the shop</h1>\n<p>old line that stays here</p>\n<p>  A NEW   paragraph, added  </p>\n',
                     'style.css': 'body { color: navy; }\n.hero { background: url(hero.png) }\n'}
        self.assertEqual(M.fix_marks(source, candidate), ['<p> a new paragraph, added </p>', '.hero { background: url(hero.png) }'])

    def test_a_line_the_source_had_in_another_file_still_counts_as_added(self):
        source = {'a.html': '<p>the very same line here</p>'}
        candidate = {'a.html': '<p>the very same line here</p>', 'b.html': '<p>the very same line here</p>'}
        self.assertEqual(M.fix_marks(source, candidate), ['<p>the very same line here</p>'])

    def test_lines_the_source_already_had_are_not_marks(self):
        source = {'a.js': 'const total = items.length + extra;\nfunction render() { return 1; }'}
        candidate = {'a.js': 'const total = items.length + extra;\nfunction render() { return 1; }'}
        self.assertEqual(M.fix_marks(source, candidate), [])

    def test_whitespace_collapsed_and_lowercased(self):
        out = M.fix_marks({}, {'a.html': '\t<DIV   Class="Hero">\n   Welcome   Home   Friends  \n'})
        self.assertEqual(out, ['welcome home friends', '<div class="hero">'])

    def test_exclusions(self):
        candidate = {'a.js': '\n'.join([
            "import React from 'react';", "import './global.css';", "export { thing } from './thing';",
            "const fs = require('fs-extra-module');", '@import url(other.css);',
            '// a comment that is long enough to count', '/* a block comment that is long enough */',
            ' * a continuation comment line long enough', '<!-- an html comment that is long enough -->',
            '}); ]);   );;;;;;;;;;;;;;;;;;;;', 'short line',                      # brackets only; < 16 chars
            'const keptValue = computeTheTotal(items);'])}
        self.assertEqual(M.fix_marks({}, candidate), ['const keptvalue = computethetotal(items);'])

    def test_text_files_only(self):
        line = 'const addedLine = computeSomething();'
        candidate = {f'f{suffix}': line for suffix in ('.py', '.png', '.svg', '.txt', '.lock', '.yml', '')}
        self.assertEqual(M.fix_marks({}, candidate), [])
        for suffix in ('.html', '.css', '.js', '.ts', '.tsx', '.jsx', '.json', '.md'):
            self.assertEqual(len(M.fix_marks({}, {f'f{suffix}': line})), 1, suffix)

    def test_a_binary_value_is_skipped(self):
        self.assertEqual(M.fix_marks({}, {'a.html': b'<p>bytes not text here</p>'}), [])

    def test_at_most_eight_longest_first(self):
        lines = [f'<p>{"x" * n} line number {n}</p>' for n in range(1, 13)]
        out = M.fix_marks({}, {'a.html': '\n'.join(lines)})
        self.assertEqual(len(out), 8)
        self.assertEqual(out, sorted(out, key=lambda t: (-len(t), t)))
        self.assertEqual(out[0], lines[-1].lower())

    def test_order_is_deterministic_whatever_the_dict_order(self):
        candidate = {'z.html': '<p>same length line zz</p>\n<p>longest line of them all here</p>',
                     'a.html': '<p>same length line aa</p>\n<p>same length line mm</p>',
                     'm.css': '.mid { color: red; margin: 0 }'}
        reversed_candidate = dict(reversed(list(candidate.items())))
        expected = ['<p>same length line aa</p>', '.mid { color: red; margin: 0 }', '<p>longest line of them all here</p>',
                    '<p>same length line mm</p>', '<p>same length line zz</p>']
        self.assertEqual(M.fix_marks({}, candidate), expected)
        self.assertEqual(M.fix_marks({}, reversed_candidate), expected)

    def test_a_line_over_200_characters_is_skipped_never_cut(self):
        long = '<p>' + 'x ' * 150 + '</p>'
        out = M.fix_marks({}, {'a.html': long + '\n<h1>the real heading</h1>'})
        self.assertEqual(out, ['<h1>the real heading</h1>'])
        edge = '<p>' + 'y z ' * 49 + '</p>'          # 3 + 196 + 4 = 203 > 200
        self.assertEqual(M.fix_marks({}, {'a.html': edge}), [])
        ok = 'word ' * 39 + 'words'                  # exactly 200 after collapsing
        self.assertEqual(len(ok), 200)
        self.assertEqual(M.fix_marks({}, {'a.html': ok}), [ok])

    def test_a_500kb_added_line_is_not_stored(self):
        out = M.fix_marks({}, {'app.js': 'var a = "' + 'q' * 540000 + '";\n<h1>kept heading</h1>'})
        self.assertEqual(out, ['<h1>kept heading</h1>'])
        self.assertLess(len(json.dumps(out)), 1000)

    def test_lockfiles_give_no_marks_and_the_heading_survives(self):
        lock = '\n'.join(f'"dependency-number-{i}": "resolved version {i}.0.0"' for i in range(10))
        candidate = {'package-lock.json': lock, 'yarn.lock': lock, 'pnpm-lock.yaml': lock, 'deps/x.lock': lock,
                     'index.html': '<h1>the real heading</h1>'}
        self.assertEqual(M.fix_marks({}, candidate), ['<h1>the real heading</h1>'])

    def test_minified_files_give_no_marks(self):
        candidate = {'app.min.js': 'function a(){return 1+1+1+1+1}', 'style.min.css': '.a{color:red;margin:0 auto;x:1}',
                     'index.html': '<h1>the real heading</h1>'}
        self.assertEqual(M.fix_marks({}, candidate), ['<h1>the real heading</h1>'])

    def test_data_urls_and_base64_are_not_marks(self):
        b64 = 'QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVphYmNkZWZnaGlqa2xtbm9wcXJzdHV2d3h5ejAxMjM0NTY3ODk='
        candidate = {'a.css': ".logo { background: url(data:image/png;base64,iVBORw0KGgo) }\nsrc: url(data:font/woff2,AAAA) format('woff2');",
                     'b.js': f'const blob = "{b64}";\n' + b64,
                     'index.html': '<h1>the real heading</h1>'}
        self.assertEqual(M.fix_marks({}, candidate), ['<h1>the real heading</h1>'])

    REAL_FIXES = [
        '<a href="https://wa.me/972501234567?text=Hello%20there">WhatsApp</a>',
        '<a href="https://www.google.com/maps/place/Dizengoff+Street,+Tel+Aviv/@32.0853,34.7818,15z">Find us</a>',
        '<a href="https://shop.example.com/sale?utm_source=newsletter&utm_medium=email&utm_campaign=summer_sale_2026">Sale</a>',
        '<iframe src="https://www.youtube.com/embed/dQw4w9WgXcQ?si=AbCdEfGhIjKlMnOp" title="Intro video"></iframe>',
        '<link href="https://fonts.googleapis.com/css2?family=Heebo:wght@400;700&display=swap" rel="stylesheet">',
        "bg-[url('/images/hero-summer-collection-2026.webp')]",
        "fetch('/api/orders', { method: 'POST', data: payload })",
        "metadata: { title: 'Summer collection', description: 'New arrivals' }",
        '<li>Update data: every morning at 7</li>',
    ]

    def test_real_customer_lines_that_mention_data_or_long_urls_are_kept(self):
        for line in self.REAL_FIXES:
            self.assertEqual(M.fix_marks({}, {'index.html': line}), [' '.join(line.split()).lower()], line)

    def test_a_base64_run_is_judged_in_the_original_case_and_only_as_a_whole_token(self):
        run = 'QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVphYmNkZWZnaGlqa2xtbm9w'
        self.assertEqual(M.fix_marks({}, {'a.js': f"const blob = '{run}';"}), [])
        self.assertEqual(M.fix_marks({}, {'a.js': f'const blob = "{run}==";'}), [])
        for with_punctuation in (f'const link = "https://x.example.com/{run}";', f'const key = "{run}-{run}";'):
            self.assertEqual(len(M.fix_marks({}, {'a.js': with_punctuation})), 1, with_punctuation)

    def test_one_large_file_does_not_fill_every_slot(self):
        css = '\n'.join(f'.rule-number-{i} {{ color: red; margin: {i}px }}' for i in range(10))
        out = M.fix_marks({}, {'site.css': css, 'index.html': '<h1>the real heading</h1>'})
        self.assertIn('<h1>the real heading</h1>', out)
        self.assertEqual(len(out), 8)
        self.assertEqual(out, M.fix_marks({}, {'index.html': '<h1>the real heading</h1>', 'site.css': css}))

    def test_source_files_come_before_json(self):
        candidate = {'a.json': '\n'.join(f'"key{i}": "value number {i}"' for i in range(10)),
                     'z.md': '\n'.join(f'a sentence in the notes, number {i}' for i in range(8))}
        out = M.fix_marks({}, candidate)
        self.assertEqual(len(out), 8)
        self.assertTrue(all(m.startswith('a sentence') for m in out), out)
        only_json = M.fix_marks({}, {'a.json': '"key": "value number one"'})
        self.assertEqual(only_json, ['"key": "value number one"'])

    def test_the_marks_evidence_is_bounded(self):
        lines = [f'<p>{"z " * n}bounded line {n}</p>' for n in range(5, 90, 5)]
        marks = M.fix_marks({}, {f'f{i}.html': l for i, l in enumerate(lines)})
        self.assertEqual(len(marks), 8)
        self.assertLessEqual(sum(len(m) for m in marks), 8 * 200)
        many = _Spec()
        many.acceptance = tuple(_Spec._A(f'A{i}', 'c' * 500) for i in range(20))
        out = worker_tasks._modification_fix_marks_evidence(
            'record', modification_id='m', source_repository={}, candidate_repository={'a.html': '<h1>a heading here</h1>'},
            spec=many, acceptance_ids=tuple(f'A{i}' for i in range(20)))
        criteria = out['fix_marks']['criteria']
        self.assertEqual(len(criteria), 8)
        self.assertTrue(all(len(c) == 200 for c in criteria))
        self.assertLessEqual(len(json.dumps(out)), 8 * 200 + 8 * 200 + 200)

    def test_duplicates_across_files_are_one_mark(self):
        out = M.fix_marks({}, {'a.html': '<p>the very same line here</p>', 'b.html': '<p>the very same line here</p>'})
        self.assertEqual(out, ['<p>the very same line here</p>'])


FIX_REPO = {'index.html': '<h1>Welcome to the todo shop</h1>\nBROKEN'}


class _FixRepairer:
    def repair(self, **kwargs):
        return parse_patch({'files': [{'path': 'index.html',
                                       'content': '<h1>Welcome to the todo shop</h1>\n<ul id="todo-list-secret-marker"></ul>\nWORKING'}]})


class _FixExecutor:
    def execute(self, *, repository, spec):
        from omni_prod.autonomous_core import AcceptanceFailure, ExecutionReport
        if 'WORKING' in repository.get('index.html', ''):
            return ExecutionReport(True)
        return ExecutionReport(False, (AcceptanceFailure('A1', 'not working', 'index.html'),), 'failed log')


def _fix_harness():
    h = ModHarness(repo=FIX_REPO, repairer=_FixRepairer(), executor=_FixExecutor())
    h.workspace.pool = None        # record mode on a worker without a pool: a recorded error, never a failed change
    return h


class ModificationPathTests(unittest.TestCase):
    def test_off_keeps_the_evidence_exactly_as_it_was(self):
        with mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': ''}):
            h = _fix_harness()
            self.assertEqual(h.run(), 'READY_FOR_REVIEW')
        self.assertNotIn('project_memory', h.jobs.final['evidence_json'])
        self.assertNotIn('fix_marks', h.jobs.final['evidence_json'])

    def test_record_writes_fix_marks_with_the_criteria_texts(self):
        for mode in ('record', 'inject'):
            with mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': mode}):
                h = _fix_harness()
                self.assertEqual(h.run(), 'READY_FOR_REVIEW')
            evidence = h.jobs.final['evidence_json']
            self.assertEqual(evidence['fix_marks']['marks'], ['<ul id="todo-list-secret-marker"></ul>'])
            self.assertEqual(evidence['fix_marks']['criteria'], ['home shows todo list'])      # the TEXT of A1, not its id
            self.assertEqual(evidence['project_memory'], {'error': 'LookupError', 'missing': list(M.MEMORY_SECTIONS)})

    def test_an_unknown_flag_fails_the_change_loudly(self):
        with mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': 'bogus'}):
            h = _fix_harness()
            with self.assertRaises(ValueError):
                h.run()
        self.assertEqual(h.jobs.final['status'], 'FAILED')

    def test_a_fix_marks_fragment_never_reaches_a_log_line(self):
        with mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': 'record'}):
            with self.assertLogs(level=logging.DEBUG) as captured:
                logging.getLogger('omni_prod.test').debug('marker so that assertLogs has a record')
                h = _fix_harness()
                h.run()
        text = '\n'.join(f'{r.getMessage()} {r.exc_text or ""} {r.args}' for r in captured.records)
        self.assertIn('PROJECT_MEMORY_FIX_MARKS id=mod_1 marks=1 criteria=1', text)       # counts only
        self.assertNotIn('todo-list-secret-marker', text)
        self.assertNotIn('home shows todo list', text)

    def test_a_failure_to_compute_fix_marks_is_logged_by_class_name_only(self):
        with mock.patch.object(M, 'fix_marks', side_effect=KeyError('todo-list-secret-marker')):
            with self.assertLogs(level=logging.ERROR) as captured:
                out = worker_tasks._modification_fix_marks_evidence(
                    'record', modification_id='mod_9', source_repository={}, candidate_repository={'a.html': 'x'},
                    spec=SPEC_OBJ, acceptance_ids=())
        self.assertEqual(out, {})
        text = ' '.join(r.getMessage() for r in captured.records)
        self.assertIn('error=KeyError', text)
        self.assertNotIn('todo-list-secret-marker', text)


class BuildPathTests(unittest.TestCase):
    def _run(self, mode, **harness):
        h = BuildHarness(**harness)
        h.jobs.request = dict(h.jobs.request, public_project_id=None)           # an unbound (legacy) request
        h.workspace.pool = None
        with mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': mode}):
            return h, h.run()

    def test_off_adds_nothing(self):
        h, status = self._run('')
        self.assertEqual(status, 'ready')
        self.assertNotIn('project_memory', h.final['evidence_json'])

    def test_an_unbound_build_records_missing_public_id_and_no_digest(self):
        h, status = self._run('record')
        self.assertEqual(status, 'ready')
        record = h.final['evidence_json']['project_memory']
        self.assertEqual(set(record), TEXT_FIELDS)
        self.assertEqual((record['chars'], record['missing']), (0, ['no_public_project', 'no_build_contract']))

    def test_the_record_survives_a_failed_build(self):
        h = BuildHarness(engine_exc=RuntimeError('engine down'))
        h.jobs.request = dict(h.jobs.request, public_project_id=None)
        h.workspace.pool = None
        with mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': 'record'}):
            with self.assertRaises(RuntimeError):
                h.run()
        self.assertEqual(h.final['target'], BuildStatus.FAILED)
        self.assertIn('project_memory', h.final['evidence_json'])

    def test_an_unknown_flag_fails_the_build_loudly(self):
        h = BuildHarness()
        with mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': 'bogus'}):
            with self.assertRaises(ValueError):
                h.run()
        self.assertEqual(h.final['target'], BuildStatus.FAILED)


class EveryEvidencePathTests(unittest.TestCase):
    """Each terminal path of the two jobs carries evidence_json['project_memory'] with its four keys (the real job function,
    the harnesses of the existing tests of that path). The request is unbound, so no query is made: the record is the
    missing-keys one, which has the same four keys."""

    def setUp(self):
        patcher = mock.patch.dict(os.environ, {'OMNI_PROJECT_MEMORY': 'record'})
        patcher.start()
        self.addCleanup(patcher.stop)
        keys = mock.patch.object(worker_tasks, 'contract_keys_for_version', return_value=(None, None))
        keys.start()
        self.addCleanup(keys.stop)

    def assertRecorded(self, evidence):
        self.assertEqual(set(evidence['project_memory']), TEXT_FIELDS)

    def test_build_cancelled(self):
        from omni_prod.build_control import BuildCancelled
        h = BuildHarness(calls=2, engine_exc=BuildCancelled('build bld_1 stopped by its owner'))
        h.jobs.request = dict(h.jobs.request, public_project_id=None)
        h.workspace.pool = None
        self.assertEqual(h.run(), 'cancelled')
        self.assertEqual(h.final['target'], BuildStatus.CANCELLED)
        self.assertRecorded(h.final['evidence_json'])

    def test_build_infrastructure_blocked(self):
        from omni_prod.infrastructure_provisioner import (
            InfrastructureProvisioningService, InfrastructureStageBlocked, MemoryInfrastructureBindingRepository,
            UnconfiguredInfrastructureProvisioner)
        from omni_prod.product_architect import ProductArchitect
        from tests.m5_worker_harness import ContractBuildHarness
        from tests.test_m5_infrastructure_contracts import PROMPT
        contract = ProductArchitect().compile(PROMPT, project_id='prj_gate', contract_version=1)
        harness = ContractBuildHarness(contract)
        stage = InfrastructureProvisioningService(provisioner=UnconfiguredInfrastructureProvisioner(reason='absent'),
                                                  repository=MemoryInfrastructureBindingRepository())
        harness.jobs.request = dict(harness.jobs.request, public_project_id=None)     # unbound: no query
        harness.workspace.pool = None
        with self.assertRaises(InfrastructureStageBlocked):
            harness.run(infrastructure_stage=stage)
        self.assertEqual(harness.final['error_code'], 'infrastructure_not_configured')
        self.assertRecorded(harness.final['evidence_json'])

    def test_build_capability_blocked(self):
        from decimal import Decimal
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from tests.test_m495_worker_capabilities import BlockingStage, FakeJobs, passing_engine, plan_with_3d, platform_for
        plan = plan_with_3d()
        jobs = FakeJobs(plan)
        with self.assertRaisesRegex(Exception, 'NOT_CONFIGURED'):
            worker_tasks._run_live_build_job(
                'b1', jobs=jobs, platform=platform_for(plan), workspace=MagicMock(),
                components_factory=lambda: (passing_engine(), SimpleNamespace(
                    state=SimpleNamespace(external_spend_usd=Decimal('0'), external_calls=0), events=[],
                    bind_budget=lambda ceiling: {'effective_budget_usd': str(ceiling)},
                    complete=lambda **kw: self.fail('no model call before a NOT_CONFIGURED capability blocks'))),
                quality_fn=lambda **kw: None, security_fn=lambda repo: None, capability_stage=BlockingStage())
        self.assertEqual(jobs.transitions[-1]['error_code'], 'capability_not_configured')
        self.assertRecorded(jobs.transitions[-1]['evidence_json'])

    def test_change_cancelled(self):
        from omni_prod.build_control import BuildCancelled

        class Cancelling:
            def classify(self, **kw):
                raise BuildCancelled('change mod_1 stopped by its owner')
        h = _fix_harness()
        h.workspace.pool = object()
        h.classifier = Cancelling()
        self.assertEqual(h.run(), 'CANCELLED')
        self.assertRecorded(h.jobs.final['evidence_json'])

    def test_change_failed_by_an_exception(self):
        from tests.test_m4_worker import RaisingRepairer
        h = ModHarness(repairer=RaisingRepairer())
        h.workspace.pool = object()      # never queried: the lineage lookup is patched, the request unbound
        with self.assertRaises(RuntimeError):
            h.run()
        self.assertEqual(h.jobs.final['error_code'], 'worker_exception')
        self.assertRecorded(h.jobs.final['evidence_json'])

    def test_change_result_not_saved(self):
        from decimal import Decimal
        from types import SimpleNamespace
        from omni_prod import shot_fix as SF
        from omni_prod.product_spec import ProductSpec
        from omni_prod.provider_usage import ProviderUsageLedger
        from tests.test_change_measurement import EVOLVED_SPEC, _harness, _usage
        request = {'project_id': 'tenant_abc', 'user_id': 'u1', 'source_version_id': 'v10', 'target_markets': ('US',),
                   'rights_evidence': [], 'followup': f"{SF.REF_MARK}prj_1:{'a' * 64}\nthe button is cut off"}
        h = _harness(category='change_request', spend='0.20', calls=1, request=request,
                     ledger=ProviderUsageLedger([_usage('r1', Decimal('0.0090'))]))
        h.workspace.pool = object()      # never queried: the lineage lookup is patched, the request unbound
        h.subs.reserved_credits.return_value = 0
        outcome = SimpleNamespace(
            kind='shot_fix', status='ready_for_review', billable=True, repair_rounds=0, gates=None,
            assessment=SimpleNamespace(category='change_request', reason='screenshot fix', acceptance_ids=()),
            source_repository={}, candidate_repository={'app.py': 'WORKING'},
            candidate_spec=ProductSpec.from_dict(EVOLVED_SPEC), to_evidence_dict=lambda: {'kind': 'shot_fix'})
        real_complete, calls = h.jobs.complete, []

        def complete(modification_id, **kw):
            calls.append(kw)
            if len(calls) == 1:
                raise RuntimeError('the database refused the completion')
            return real_complete(modification_id, **kw)
        h.jobs.complete = complete
        with mock.patch.object(worker_tasks, 'CandidateModificationEngine',
                               lambda **kw: SimpleNamespace(propose=lambda **k: outcome)):
            with self.assertRaises(RuntimeError):
                h.run()
        self.assertEqual(h.jobs.final['error_code'], 'result_not_saved')
        self.assertRecorded(h.jobs.final['evidence_json'])


if __name__ == '__main__':
    unittest.main()


class WorkerStartupTests(unittest.TestCase):
    """Coordinator 2026-12-20 on #834: a wrong OMNI_PROJECT_MEMORY stops the worker at start (deploy-worker's health step
    sees it), so a customer build never fails on a typo; the in-job parse stays as a second guard."""

    def test_a_wrong_value_stops_the_worker_and_a_right_one_goes_on(self):
        import types
        from fake_modules import fake_modules
        from omni_prod import evidence_export, worker

        class Started(Exception):
            """The worker got past the flag checks and started connecting to its queue."""
        redis = types.ModuleType('redis')
        redis.Redis = mock.MagicMock(**{'from_url.side_effect': Started})
        rq = types.ModuleType('rq')
        rq.Queue = rq.Worker = mock.MagicMock()
        base = {'OMNI_REDIS_URL': 'redis://127.0.0.1:1', 'OMNI_VISUAL_MOTION': 'off'}
        with fake_modules({'redis': redis, 'rq': rq}), \
                mock.patch('omni_prod.secret_redaction.install_log_redaction'), \
                mock.patch('omni_prod.build_incidents.config_from_env'):
            with mock.patch.dict(os.environ, {**base, 'OMNI_PROJECT_MEMORY': 'recrod'}):
                with self.assertRaises(ValueError):
                    worker.main()
            for good in ('record', 'off', 'inject'):
                with mock.patch.dict(os.environ, {**base, 'OMNI_PROJECT_MEMORY': good}), self.assertRaises(Started):
                    worker.main()
        self.assertIn('OMNI_PROJECT_MEMORY', evidence_export.NON_SECRET_FLAGS)
