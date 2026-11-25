"""Golden E2E producer (the owner's plan v3, S1.2): .github/workflows/golden-e2e.yml and omni_prod/golden_e2e.py.

The workflows are read as committed. The caps step is RUN as committed (its own `run` text, with bash, in the
repository), so a dispatch without the owner's caps is shown to stop before the worker host is touched. The bundle the
producer writes goes through the real tools/verify_golden_evidence.py: filled with complete sample fields it passes;
with the producer's own values for the three parts the platform has no source for, it fails naming exactly those
parts. The PutObserver is driven by the real S3ArtifactStore (boto3) against a local S3-compatible endpoint.
No live build, no model call, no database. Mutations: tests/negative_controls/golden_e2e_producer.json."""
from __future__ import annotations

import contextlib
from datetime import datetime, timedelta
from decimal import Decimal
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock
import zipfile

import yaml

from omni_prod import golden_e2e as G

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / '.github' / 'workflows'
VERIFIER = ROOT / 'tools' / 'verify_golden_evidence.py'
FRESHNESS = ROOT / 'scripts' / 'check_critical_path_freshness.py'
PNG = bytes.fromhex('89504e470d0a1a0a0000000d4948445200000001000000010804000000b51c0c02'
                    '0000000b4944415478da6364f80f00010501012718e3660000000049454e44ae426082')


def load(name):
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding='utf-8'))


def step(job, name):
    [found] = [s for s in job['steps'] if s.get('name') == name]
    return found


def all_steps(doc):
    for job_name, job in doc['jobs'].items():
        for s in job.get('steps') or []:
            yield job_name, s


class TheWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = (WORKFLOWS / 'golden-e2e.yml').read_text(encoding='utf-8')
        cls.wf = yaml.safe_load(cls.text)
        cls.gate = load('golden-evidence-gate.yml')
        cls.rehearsal = load('golden-rehearsal.yml')
        cls.producer = cls.wf['jobs']['golden-e2e-producer']
        cls.produce = step(cls.producer, 'Run one Golden E2E build through the customer path')

    def test_it_is_dispatched_by_hand_only(self):
        self.assertEqual(list(self.wf[True]), ['workflow_dispatch'])     # no schedule, push, pull_request or other

    def test_both_caps_are_required_inputs_with_no_usable_default(self):
        inputs = self.wf[True]['workflow_dispatch']['inputs']
        for name in ('max_cost_usd', 'max_elapsed_ms'):
            with self.subTest(cap=name):
                self.assertIs(inputs[name]['required'], True)
                self.assertEqual(inputs[name]['default'], '')

    def run_caps_step(self, cost, elapsed):
        caps = self.wf['jobs']['caps']
        s = step(caps, "Refuse a dispatch without the owner's caps")
        self.assertEqual(s['env'], {'MAX_COST_USD': '${{ inputs.max_cost_usd }}',
                                    'MAX_ELAPSED_MS': '${{ inputs.max_elapsed_ms }}'})
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'github_output'
            output.write_text('')
            env = {k: v for k, v in os.environ.items() if k not in ('MAX_COST_USD', 'MAX_ELAPSED_MS')}
            env.update(GITHUB_OUTPUT=str(output))
            if cost is not None:
                env['MAX_COST_USD'] = cost
            if elapsed is not None:
                env['MAX_ELAPSED_MS'] = elapsed
            p = subprocess.run(['bash', '-c', s['run']], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60)
            return p.returncode, p.stdout + p.stderr, output.read_text()

    def test_a_dispatch_without_caps_stops_before_the_build(self):
        caps = self.wf['jobs']['caps']
        self.assertEqual(caps['runs-on'], 'ubuntu-latest')                  # the worker host is not touched
        self.assertEqual(self.producer['needs'], 'caps')
        for cost, elapsed in ((None, None), ('', ''), ('', '1200000'), ('0.50', ''), ('0', '1200000'),
                              ('-1', '1200000'), ('2.01', '1200000'), ('1e3', '1200000'), (' 0.50', '1200000'),
                              ('0.50', '0'), ('0.50', '12.5'), ('0.50', str(G.MAX_ELAPSED_MS_LIMIT + 1))):
            with self.subTest(cost=cost, elapsed=elapsed):
                rc, out, written = self.run_caps_step(cost, elapsed)
                self.assertEqual(rc, 1, out)
                self.assertIn('::error title=golden-e2e refused::', out)
                self.assertIn('Nothing was built and nothing was spent.', out)
                self.assertEqual(written, '')                              # the producer and the gate get no caps
        rc, out, written = self.run_caps_step('0.50', '1200000')
        self.assertEqual(rc, 0, out)
        self.assertEqual(written, 'max_cost_usd=0.50\nmax_elapsed_ms=1200000\n')

    def test_the_producer_builds_on_the_worker_the_way_the_rehearsal_does(self):
        rehearsal = self.rehearsal['jobs']['rehearsal']
        self.assertEqual(self.producer['runs-on'], rehearsal['runs-on'])
        rehearse = step(rehearsal, 'Rehearse one build')
        self.assertEqual(self.producer['defaults']['run']['working-directory'], rehearse['working-directory'])
        [redaction] = re.findall(r"sed -E '[^']+'", rehearse['run'])
        run = self.produce['run']
        self.assertIn(redaction, run)
        for piece in ('docker compose run --rm --no-deps -T', '-e OMNI_EXTERNAL_BUDGET_USD="$MAX_COST"',
                      '-e OMNI_EXTERNAL_CALLS_PER_BUILD=40', 'worker python -m omni_prod.golden_e2e run',
                      'rc=${PIPESTATUS[0]}', 'exit $rc'):
            self.assertIn(piece, run)
        self.assertIn('OMNI_EXTERNAL_CALLS_PER_BUILD=40', rehearse['run'])
        self.assertEqual(self.produce['env']['MAX_COST'], '${{ needs.caps.outputs.max_cost_usd }}')
        self.assertIn('-e GOLDEN_MAX_COST_USD="$MAX_COST"', run)          # the producer checks the ceiling is the cap

    def test_the_producer_uploads_the_artifact_the_gate_downloads(self):
        [download] = [s for s in self.gate['jobs']['verify']['steps']
                      if str(s.get('uses', '')).startswith('actions/download-artifact')]
        upload = step(self.producer, 'Upload the evidence bundle')
        self.assertTrue(upload['uses'].startswith('actions/upload-artifact'))
        self.assertEqual(upload['with']['name'], download['with']['name'])
        self.assertEqual(upload['with']['name'], 'golden-e2e-evidence')
        self.assertEqual(upload['with']['if-no-files-found'], 'error')
        self.assertIn('always()', upload['if'])
        # The directory uploaded is the one the producer writes: GOLDEN_OUT inside the container, mounted from here.
        self.assertEqual(upload['with']['path'], '${{ runner.temp }}/golden/evidence')
        self.assertIn('-v "$RUNNER_TEMP/golden:/golden-out"', self.produce['run'])
        self.assertIn('-e GOLDEN_OUT=/golden-out/evidence', self.produce['run'])

    def test_the_gate_is_called_with_every_input_it_declares(self):
        self.assertEqual(list(self.gate[True]), ['workflow_call'])
        job = self.wf['jobs']['golden-evidence']
        self.assertEqual(job['uses'], './.github/workflows/golden-evidence-gate.yml')
        self.assertEqual(set(job['with']), set(self.gate[True]['workflow_call']['inputs']))
        self.assertEqual(job['with'], {
            'build_id': '${{ needs.golden-e2e-producer.outputs.build_id }}',
            'expected_commit': '${{ github.sha }}',
            'max_cost_usd': '${{ needs.caps.outputs.max_cost_usd }}',
            'max_elapsed_ms': '${{ needs.caps.outputs.max_elapsed_ms }}'})
        self.assertEqual(job['needs'], ['caps', 'golden-e2e-producer'])
        self.assertIn('always()', job['if'])                       # a failed producer still gets its four FAILs
        self.assertIn("needs.caps.result == 'success'", job['if'])
        self.assertEqual(self.producer['outputs']['build_id'], '${{ steps.produce.outputs.build_id }}')
        self.assertEqual(self.produce['id'], 'produce')
        self.assertIn('echo "build_id=', self.produce['run'])
        self.assertIn('>> "$GITHUB_OUTPUT"', self.produce['run'])

    def test_the_gate_holds_what_the_freshness_check_reads(self):
        sys.path.insert(0, str(ROOT))
        try:
            from scripts.check_critical_path_freshness import GOLDEN_STEP, TRUSTED_EVENTS
        finally:
            sys.path.remove(str(ROOT))
        self.assertIn('workflow_dispatch', TRUSTED_EVENTS)
        verify = self.gate['jobs']['verify']
        self.assertIn(GOLDEN_STEP, [s.get('name') for s in verify['steps']])
        verdict = [s for s in verify['steps'] if str(s.get('uses', '')).startswith('actions/upload-artifact')]
        self.assertEqual([s['with']['name'] for s in verdict], ['golden-evidence-verdict'])
        self.assertIn("name='golden-evidence-verdict'", FRESHNESS.read_text(encoding='utf-8'))

    def test_nothing_hides_a_failure(self):
        for job_name, job in self.wf['jobs'].items():
            self.assertNotIn('continue-on-error', job, job_name)
        for job_name, s in all_steps(self.wf):
            with self.subTest(job=job_name, step=s.get('name') or s.get('uses')):
                self.assertNotIn('continue-on-error', s)
                self.assertNotIn('|| true', str(s.get('run', '')))
        enforce = step(self.gate['jobs']['verify'], 'Enforce all four Golden E2E requirements')
        self.assertNotIn('continue-on-error', enforce)
        self.assertNotIn('|| true', enforce['run'])
        self.assertIn('set -euo pipefail', enforce['run'])

    def test_no_expression_or_secret_is_interpolated_into_a_run(self):
        env_values = []
        for job_name, s in all_steps(self.wf):
            with self.subTest(job=job_name, step=s.get('name') or s.get('uses')):
                self.assertNotIn('${{', str(s.get('run', '')))           # inputs, outputs and secrets come via env
            env_values += [str(v) for v in (s.get('env') or {}).values()]
        # A secret may appear only as an env value of a step, never in run text or anywhere else.
        self.assertEqual(self.text.count('secrets.'), sum(v.count('secrets.') for v in env_values))

    def test_the_build_worker_is_always_restarted(self):
        names = [s.get('name') for s in self.producer['steps']]
        drain = names.index('Drain the build worker (the build runs in a one-off worker under the cap)')
        produce = names.index('Run one Golden E2E build through the customer path')
        restart = names.index('Always restart the build worker')
        self.assertLess(drain, produce)
        self.assertLess(produce, restart)
        self.assertIn('docker compose stop -t 1500 worker', self.producer['steps'][drain]['run'])
        s = self.producer['steps'][restart]
        self.assertEqual(s['if'], 'always()')
        self.assertIn('docker compose start worker', s['run'])
        self.assertIn('set -euo pipefail', s['run'])                    # a worker that does not start fails the run

    def test_the_deployed_commit_must_be_the_dispatched_commit(self):
        first = self.producer['steps'][0]
        self.assertEqual(first['name'], 'Refuse unless the deployed worker runs the dispatched commit')
        self.assertEqual(first['env'], {'EXPECTED_COMMIT': '${{ github.sha }}'})
        for piece in ('org.opencontainers.image.revision', '"$revision" != "$EXPECTED_COMMIT"', 'exit 1',
                      'echo "commit=$revision" >> "$GITHUB_OUTPUT"'):
            self.assertIn(piece, first['run'])
        self.assertEqual(self.produce['env']['COMMIT'], '${{ steps.deployed.outputs.commit }}')

    def test_the_time_cap_limit_is_the_producer_step_limit(self):
        self.assertEqual(self.produce['timeout-minutes'], G.STEP_MINUTES)
        self.assertEqual(G.MAX_ELAPSED_MS_LIMIT, G.STEP_MINUTES * 60_000)
        self.assertGreater(self.producer['timeout-minutes'], 27 + G.STEP_MINUTES)


def fake_clock(start_wall_ns=1_763_000_000_123_456_789, start_mono=5_000_000_999_999):
    readings = iter([start_mono])
    clock = G.Clock(wall_ns=lambda: start_wall_ns, mono_ns=lambda: next(readings))
    clock.start()
    return clock


class TheBundle(unittest.TestCase):
    IDENTITY = {'run_id': '4242', 'build_id': 'bld_golden_test', 'commit': 'c' * 40}
    REQUIREMENTS = [{'id': 'A1', 'text': 'קביעת תור עם שם וטלפון'}, {'id': 'A2', 'text': 'ביטול תור'}]

    def bundle(self, root, *, channel, browser, screenshot, infra):
        clock = fake_clock()
        t0 = clock.start_mono
        submitted, accepted, written, read, opened, verified = (t0, t0 + 2_500_000_999, t0 + 70_000_000_001,
                                                                t0 + 71_000_000_000, t0 + 71_400_000_000,
                                                                t0 + 95_123_999_999)
        data = io.BytesIO()
        with zipfile.ZipFile(data, 'w') as z:
            z.writestr('app.py', 'print("שלום")\n')
            z.writestr('.omni/project.json', '{"port": 8000}')
        artifact = data.getvalue()
        sha = hashlib.sha256(artifact).hexdigest()
        attempts = [('att_1', 'req-1', Decimal('0.01234500'), None), ('att_2', None, Decimal('0E-8'), None),
                    ('att_3', 'req-3', Decimal('0.02000000'), Decimal('0.01900000'))]
        ledger, request_ids, total = G.cost_ledger(attempts, [('cap-1', Decimal('0.00300000'))], infra,
                                                   reported_external_calls='3', capability_attempts=1)
        report = {'checks': [
            {'step_id': 's1', 'kind': 'data_create', 'acceptance_ids': ['A1'], 'passed': True, 'detail': 'created',
             'http_status': 201},
            {'step_id': 's2', 'kind': 'data_delete', 'acceptance_ids': ['A2', 'A1'], 'passed': True,
             'detail': 'removed', 'http_status': 200}]}
        checks = G.preview_checks(self.REQUIREMENTS, report)
        manifest = G.write_bundle(
            root, self.IDENTITY,
            input_receipt={'prompt': 'אתר לניהול תורים למספרה', 'channel': channel,
                           'submitted_at': clock.utc(submitted), 'accepted_at': clock.utc(accepted),
                           'requirements': self.REQUIREMENTS, 'provider_request_ids': request_ids},
            r2_receipt={'provider': G.r2_provider('https://acct.r2.cloudflarestorage.com'), 'bucket': 'artifacts',
                        'key': f'repositories/{sha}.zip', 'version_id': 'v_golden', 'put_status': 200,
                        'get_status': 200, 'written_at': clock.utc(written), 'readback_at': clock.utc(read),
                        'bytes_written': len(artifact), 'file_count': 2, 'sha256': sha, 'readback_sha256': sha},
            artifact=artifact,
            preview_receipt={'url': 'https://prv-0123456789abcdef.preview.example', 'http_status': 200,
                             'browser': browser, 'status': 'PASS', 'version_id': 'v_golden', 'artifact_sha256': sha,
                             'opened_at': clock.utc(opened), 'verified_at': clock.utc(verified), 'checks': checks},
            screenshot=screenshot,
            accounting=G.accounting_receipt(clock, submitted=submitted, accepted=accepted, verified=verified,
                                            total=total),
            ledger=ledger)
        return manifest, total

    def verify(self, manifest, max_cost='0.50', max_ms='600000'):
        p = subprocess.run([sys.executable, str(VERIFIER), str(manifest), '--run-id', self.IDENTITY['run_id'],
                            '--build-id', self.IDENTITY['build_id'], '--commit', self.IDENTITY['commit'],
                            '--max-cost-usd', max_cost, '--max-elapsed-ms', max_ms],
                           capture_output=True, text=True, timeout=60)
        return p.returncode, json.loads(p.stdout)

    def test_a_filled_bundle_passes_the_gate(self):
        infra = [{'id': 'compute-1', 'kind': 'compute', 'actual_cost_usd': '0.004', 'basis': 'reconciled',
                  'source_id': 'invoice-line-compute'},
                 {'id': 'storage-1', 'kind': 'storage', 'actual_cost_usd': '0', 'basis': 'measured',
                  'source_id': 'r2-put-request'},
                 {'id': 'egress-1', 'kind': 'egress', 'actual_cost_usd': '0', 'basis': 'measured',
                  'source_id': 'r2-get-request'}]
        with tempfile.TemporaryDirectory() as tmp:
            manifest, total = self.bundle(tmp, channel='customer_ui', browser='playwright', screenshot=PNG, infra=infra)
            rc, report = self.verify(manifest)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report['status'], 'PASS')
        self.assertEqual(report['cost_status'], 'KNOWN')
        self.assertEqual(Decimal(report['actual_cost_usd']), Decimal('0.012345') + Decimal('0.019') + Decimal('0.003')
                         + Decimal('0.004'))
        self.assertEqual(report['actual_cost_usd'], total)
        self.assertEqual(report['elapsed_ms'], 95_123)

    def test_a_filled_bundle_is_refused_above_the_caps(self):
        infra = [{'id': f'{k}-1', 'kind': k, 'actual_cost_usd': '0', 'basis': 'reconciled', 'source_id': f'{k}-src'}
                 for k in G.INFRA_KINDS]
        with tempfile.TemporaryDirectory() as tmp:
            manifest, _ = self.bundle(tmp, channel='customer_ui', browser='playwright', screenshot=PNG, infra=infra)
            for max_cost, max_ms, error in (('0.03', '600000', 'cost_budget_exceeded'),
                                            ('0.50', '95122', 'time_limit_exceeded')):
                with self.subTest(error=error):
                    rc, report = self.verify(manifest, max_cost, max_ms)
                    self.assertEqual(rc, 1)
                    self.assertEqual(report['checks']['accounting']['errors'], [error])

    def test_the_producer_values_today_fail_the_gate_naming_each_gap(self):
        with tempfile.TemporaryDirectory() as tmp:
            manifest, total = self.bundle(tmp, channel=G.CHANNEL, browser=G.BROWSER_RUNNER, screenshot=None, infra=())
            rc, report = self.verify(manifest)
            ledger = json.loads((Path(tmp) / 'ledger.json').read_text(encoding='utf-8'))
            preview = json.loads((Path(tmp) / 'preview.json').read_text(encoding='utf-8'))
        self.assertEqual(rc, 1)
        self.assertIsNone(total)
        self.assertEqual(report['cost_status'], 'UNKNOWN')
        self.assertIsNone(report['actual_cost_usd'])
        errors = {name: check['errors'] for name, check in report['checks'].items()}
        self.assertEqual(errors, {'input': ['input_did_not_use_customer_ui'], 'r2': [],
                                  'preview': ['browser_did_not_pass'], 'accounting': ['cost_UNKNOWN']})
        self.assertEqual(report['checks']['r2']['status'], 'PASS')
        self.assertIs(ledger['complete'], False)
        self.assertEqual(ledger['missing'], [G.NO_INFRA_SOURCE[k] for k in G.INFRA_KINDS])
        self.assertIsNone(preview['screenshot'])                            # no screenshot is ever made up

    def test_the_clock_makes_every_duration_exact(self):
        clock = fake_clock()
        t0 = clock.start_mono
        self.assertTrue(clock.utc(t0).endswith('.123Z'))
        moments = [t0, t0 + 999_999, t0 + 1_000_000, t0 + 1_999_999_999, t0 + 61_000_000_001]

        def parsed(mono):
            return datetime.fromisoformat(clock.utc(mono).replace('Z', '+00:00'))
        for mono in moments:
            self.assertRegex(clock.utc(mono), r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$')
            self.assertEqual((parsed(mono) - parsed(t0)) // timedelta(milliseconds=1), (mono - t0) // 1_000_000)
            self.assertEqual(clock.ms_since_start(mono), (mono - t0) // 1_000_000)
        self.assertEqual([clock.utc(m) for m in moments], sorted(clock.utc(m) for m in moments))
        with self.assertRaises(ValueError):
            clock.utc(t0 - 1)

    def test_an_unknown_cost_is_never_zero(self):
        self.assertEqual(G.usd(Decimal('0E-8')), '0.00000000')
        for bad in ('-0.01', 'NaN', 'Infinity'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                G.usd(Decimal(bad))
        ledger, ids, total = G.cost_ledger([('att_1', 'req-1', None, None)], [('cap-1', None)], [])
        self.assertIsNone(total)
        self.assertFalse(ledger['complete'])
        self.assertEqual(ledger['entries'], [])
        self.assertEqual(ids, ['req-1', 'cap-1'])                          # the request is named even when unpriced
        self.assertIn('model call att_1: no metered or reconciled cost', ledger['missing'])
        self.assertIn('capability call cap-1: the provider reported no actual cost', ledger['missing'])
        receipt = G.accounting_receipt(fake_clock(), submitted=5_000_000_999_999, accepted=5_000_000_999_999,
                                       verified=5_000_001_999_999, total=total)
        self.assertEqual((receipt['cost_status'], receipt['actual_cost_usd']), ('UNKNOWN', None))
        # A refused call is named by its attempt; a ledger shorter than the build's own call count is incomplete.
        ledger, ids, _ = G.cost_ledger([('att_9', None, Decimal('0'), None)], [], [], reported_external_calls='2')
        self.assertEqual(ids, ['attempt:att_9'])
        self.assertEqual(ledger['entries'][0]['source_id'], 'attempt:att_9')
        self.assertIn('the build made 2 external model calls but the attempt ledger holds 1', ledger['missing'])
        ledger, _, total = G.cost_ledger([], [('cap-1', Decimal('0.003'))], [], capability_attempts=2)
        self.assertIsNone(total)
        self.assertIn('2 capability attempts but 1 usage events: an attempt without one has no known cost',
                      ledger['missing'])
        with self.assertRaises(ValueError):
            G.cost_ledger([], [], [{'kind': 'compute', 'basis': 'estimated', 'actual_cost_usd': '0'}])

    def test_every_approved_requirement_gets_its_own_check(self):
        report = {'checks': [{'step_id': 's1', 'kind': 'data_create', 'acceptance_ids': ['A1'], 'passed': True,
                              'detail': 'ok', 'http_status': 201},
                             {'step_id': 's2', 'kind': 'data_list', 'acceptance_ids': ['A1'], 'passed': False,
                              'detail': 'the new row is missing', 'http_status': 200}]}
        checks = G.preview_checks([{'id': 'A1', 'text': 'x'}, {'id': 'A2', 'text': 'y'}], report)
        self.assertEqual([(c['acceptance_id'], c['passed']) for c in checks], [('A1', False), ('A2', False)])
        self.assertIn('the new row is missing', checks[0]['detail'])
        self.assertEqual(checks[1]['detail'], 'no acceptance step covered this requirement')
        self.assertEqual(G.r2_provider('https://example.com'), 'not_r2:example.com')


class _S3(BaseHTTPRequestHandler):
    objects: dict = {}

    def do_PUT(self):
        body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
        _S3.objects[self.path] = body
        self.send_response(200)
        self.send_header('ETag', '"%s"' % hashlib.md5(body).hexdigest())
        self.send_header('Content-Length', '0')
        self.end_headers()

    def do_GET(self):
        body = _S3.objects.get(self.path)
        if body is None:
            self.send_response(404)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        self.send_response(200)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Content-Type', 'application/zip')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class ThePutObserver(unittest.TestCase):
    def test_the_upload_is_observed_as_the_store_answered_it(self):
        from omni_prod.storage import S3ArtifactStore
        server = ThreadingHTTPServer(('127.0.0.1', 0), _S3)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with mock.patch.dict(os.environ, {'NO_PROXY': '127.0.0.1,localhost', 'no_proxy': '127.0.0.1,localhost'}):
            store = S3ArtifactStore(endpoint=f'http://127.0.0.1:{server.server_port}', bucket='artifacts',
                                    access_key='test-access', secret_key='test-secret')
            clock = G.Clock()
            observer = G.PutObserver(store.client, clock)
            start = clock.start()
            data = b'PK-not-really-a-zip ' * 50
            store.put_bytes('repositories/abc.zip', data)
            status, back, read_mono = G.read_back(store.client, store.bucket, 'repositories/abc.zip', clock)
        put = observer.puts['repositories/abc.zip']
        self.assertEqual((put['status'], put['bucket'], put['bytes']), (200, 'artifacts', len(data)))
        self.assertEqual(put['sha256'], hashlib.sha256(data).hexdigest())
        self.assertLessEqual(start, put['mono'])
        self.assertLessEqual(put['mono'], read_mono)
        self.assertEqual((status, back), (200, data))


class TheLiveRunRefusesBeforeSpending(unittest.TestCase):
    GOOD = {'GOLDEN_OUT': '/nonexistent/golden', 'GOLDEN_RUN_ID': '4242', 'GOLDEN_COMMIT': 'c' * 40,
            'GOLDEN_MAX_COST_USD': '0.50', 'GOLDEN_MAX_ELAPSED_MS': '1200000', 'OMNI_EXTERNAL_BUDGET_USD': '0.50',
            'GOLDEN_PROMPT': 'אתר לניהול תורים למספרה'}

    def test_a_run_without_caps_or_under_another_ceiling_builds_nothing(self):
        cases = {'no caps': {'GOLDEN_MAX_COST_USD': '', 'GOLDEN_MAX_ELAPSED_MS': ''},
                 'another model ceiling': {'OMNI_EXTERNAL_BUDGET_USD': '2.00'},
                 'no model ceiling': {'OMNI_EXTERNAL_BUDGET_USD': None},
                 'a short commit': {'GOLDEN_COMMIT': 'c' * 12},
                 'an English request': {'GOLDEN_PROMPT': 'a booking site for a barber'}}
        with mock.patch('omni_prod.postdeploy_checks.start_api', side_effect=AssertionError('the API was started')):
            for name, change in cases.items():
                env = {**self.GOOD, **change}
                env = {k: v for k, v in env.items() if v is not None}
                with self.subTest(case=name), self.assertRaises(G.Refused):
                    G.collect(env)
            out = io.StringIO()
            with mock.patch.dict(os.environ, {**self.GOOD, 'GOLDEN_MAX_COST_USD': ''}), contextlib.redirect_stdout(out):
                self.assertEqual(G.main(['run']), 1)
        self.assertIn('::error title=golden-e2e refused::max_cost_usd is empty', out.getvalue())


if __name__ == '__main__':
    unittest.main()
