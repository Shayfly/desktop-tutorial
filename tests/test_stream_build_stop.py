"""The owner's builds of 2026-12-09/10 (bld_00440f6f, bld_32051f17): "all model routes failed: claude-opus-5-5: model
request failed: The read operation timed out; claude-fable-5-2: ... The read operation timed out".

Root cause (production rows, read-only): Fable wrote the spec in 480 s; the code call to Opus started 731 s and 720 s into a
build whose hard stop is 1020 s (queueing.BUILD_STOP_AT_SECONDS). Each read of the stream is bounded by min(idle timeout
300 s, time left) (review of #645, S2), so the socket raised at the build's stop time -- 289.5 s and 300.8 s into the call
-- and the router took it for a provider failure: bld_32051f17 then sent the code to Fable with max(1 s, time left), which
failed after 2.9 s with 5.80 USD authorized and booked at that worst case. Not a provider silence: the same streams ran
363 s (bld_0ba310e2, Opus) and 480 s (Fable) without an idle timeout.

Real path here: urllib's urlopen against a loopback HTTP server that streams server-sent events, the real socket (its
settimeout is what the gateway sets), the real OpenAICompatibleGateway, the real RoutedModelGateway with the owner's stage
plan bound by stage_routing.bind over the real catalog (only the base URL points at the loopback server), the real
BuildControl, the real worker failure_code, and for the resume the real CheckpointWriter, read_claim, resume_record, load
and AutonomousProductEngine with the real ArchitectAgent / GeneratorAgent. Only the provider's answer is scripted.
Mutations: tests/negative_controls/stream_build_stop.json.
"""
from __future__ import annotations

import json
import os
import threading
import time
import unittest
from contextlib import nullcontext
from dataclasses import replace
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from omni_prod import build_checkpoint as C
from omni_prod.attempt_ledger import TaskTaggedGateway
from omni_prod.autonomous_agents import _ARCHITECT_SYSTEM, _GENERATOR_SYSTEM, ArchitectAgent, GeneratorAgent, RepairAgent
from omni_prod.autonomous_core import AutonomousProductEngine, ExecutionReport
from omni_prod.build_control import BuildControl, BuildDeadline
from omni_prod.model_catalog import parse_model_catalog
from omni_prod.model_gateway import ModelGatewayError, ModelStreamDeadline, OpenAICompatibleGateway
from omni_prod.model_policy import ModelUsePolicy
from omni_prod.model_router import RoutingPolicy
from omni_prod.routed_gateway import RoutedModelGateway

ROOT = Path(__file__).resolve().parents[1]
OWNER = 'usr_GCWlMxENgr9vpwph'
SPEC = {'title': 'Reading list', 'summary': 'Add, list and mark books.', 'stack': ['python'],
        'requirements': [{'id': 'R1', 'text': 'Books can be added and listed', 'kind': 'functional'}],
        'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'VERSION reaches 4'}]}


def _event(e: dict) -> bytes:
    return f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode()


def _start(model):
    return _event({'type': 'message_start', 'message': {'id': 'msg_1', 'model': model, 'content': [],
                                                        'usage': {'input_tokens': 1200, 'output_tokens': 1}}})


def _answer(model, text):
    return b''.join([
        _start(model), _event({'type': 'ping'}),
        _event({'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}}),
        _event({'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'text_delta', 'text': text}}),
        _event({'type': 'content_block_stop', 'index': 0}),
        _event({'type': 'message_delta', 'delta': {'stop_reason': 'end_turn'}, 'usage': {'output_tokens': 50}}),
        _event({'type': 'message_stop'})])


class Provider:
    """A loopback Messages endpoint. `behaviour[model]`: 'pings' (message_start, then a ping every 0.1 s and nothing
    else, as a model that is still thinking with its thinking display omitted), 'silent' (message_start, then no byte),
    or 'answer' (the role's JSON answer, streamed). `requests`: (model, role) of every request received."""

    def __init__(self, behaviour: dict):
        self.behaviour, self.requests, self.stop = dict(behaviour), [], threading.Event()
        provider = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.0'

            def log_message(self, *a):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                system = body.get('system') or ''
                role = ('architect' if system.startswith(_ARCHITECT_SYSTEM) else
                        'generator' if system.startswith(_GENERATOR_SYSTEM) else 'other')
                provider.requests.append((body['model'], role))
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                how = provider.behaviour[body['model']]
                try:
                    if how == 'think':        # 15 pings 0.1 s apart (a thinking model), then the answer
                        self.wfile.write(_start(body['model']))
                        for _ in range(15):
                            time.sleep(0.1)
                            self.wfile.write(_event({'type': 'ping'}))
                            self.wfile.flush()
                        how = 'answer'
                    if how == 'answer':
                        text = json.dumps(SPEC if role == 'architect' else
                                          {'files': [{'path': 'app.py', 'content': 'VERSION = 4\n'}]})
                        self.wfile.write(_answer(body['model'], text))
                        return
                    self.wfile.write(_start(body['model']))
                    self.wfile.flush()
                    while not provider.stop.wait(0.1):
                        if how == 'pings':
                            self.wfile.write(_event({'type': 'ping'}))
                            self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError):
                    return

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}/v1'
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.stop.set()
        self.server.shutdown()
        self.server.server_close()


def _catalog(url, **endpoint_changes):
    """The real worker catalog; the staged models' endpoints point at the loopback provider (their real timeout, their
    real `stream: true`, their real prices)."""
    raw = (ROOT / 'infra' / 'worker-host' / 'model-catalog.json').read_text(encoding='utf-8')
    out = []
    for m in parse_model_catalog(raw, {e['api_key_env']: 'k' for e in json.loads(raw)}):
        if m.stage_endpoint is not None:
            m = replace(m, stage_endpoint=replace(m.stage_endpoint, base_url=url, **endpoint_changes))
        out.append(m)
    return tuple(out)


def _staged_gateway(url, control=None):
    from omni_prod import stage_routing as S
    gw = RoutedModelGateway(
        ranked=_catalog(url), routing_policy=RoutingPolicy(minimum_quality=70, prefer_cost=True),
        policy=ModelUsePolicy(zero_cost_mode=False, allow_external_fallback=True, external_budget_usd=Decimal('50'),
                              max_external_calls_per_build=100),
        gateway_factory=lambda endpoint: OpenAICompatibleGateway(endpoint), primary=None, fallback=(),
        transient_retries=1, sleep=lambda s: None)
    with mock.patch.dict(os.environ, {'OMNI_STAGE_ROUTING': 'owner'}):
        S.bind(gw, OWNER, {})
    if control is not None:                   # as build_control.install does for the worker
        gw.before_call = control.before_model_call
        gw.time_left = control.time_left
    return gw


class TheBuildStopIsNotAProviderTimeout(unittest.TestCase):
    def setUp(self):
        self.provider = Provider({'claude-opus-5-6': 'pings', 'claude-opus-5-5': 'answer', 'claude-fable-5-2': 'answer'})
        self.addCleanup(self.provider.close)

    def opus(self, **changes):
        entry = next(m for m in _catalog(self.provider.url, **changes) if m.option.model == 'claude-opus-5-6')
        return OpenAICompatibleGateway(entry.stage_endpoint)

    def test_a_read_cut_by_the_builds_stop_time_says_so_and_is_not_a_provider_failure(self):
        self.provider.behaviour['claude-opus-5-6'] = 'silent'       # only the read timeout can end it
        gw = self.opus()
        self.assertEqual(gw.endpoint.timeout_seconds, 300)           # the real catalog's idle timeout
        gw.build_time_left = lambda: 1.0
        started = time.monotonic()
        with self.assertRaises(ModelStreamDeadline) as ctx:
            gw.complete(system='s', user='u', max_tokens=100)
        self.assertLess(time.monotonic() - started, 10)
        self.assertTrue(ctx.exception.build_stop)
        self.assertTrue(ctx.exception.served)
        self.assertIn("the build's stop time", str(ctx.exception))
        self.assertIn('not a provider timeout', str(ctx.exception))
        self.assertIsInstance(ctx.exception.__cause__, TimeoutError)

    def test_a_silent_provider_still_fails_on_the_idle_timeout_by_that_name(self):
        self.provider.behaviour['claude-opus-5-6'] = 'silent'
        gw = self.opus(timeout_seconds=0.5)
        with self.assertRaises(ModelGatewayError) as ctx:
            gw.complete(system='s', user='u', max_tokens=100)
        self.assertNotIsInstance(ctx.exception, ModelStreamDeadline)
        self.assertIn('sent nothing for 0.5 s (the idle timeout)', str(ctx.exception))

    def test_pings_keep_a_stream_alive_past_the_idle_timeout(self):
        """The socket timeout is per read: pings every 0.1 s keep a 0.5 s idle timeout from firing for 2 s, until the
        stream's own bound ends it -- by that name."""
        gw = self.opus(timeout_seconds=0.5)
        gw.build_time_left = lambda: 2.0
        started = time.monotonic()
        with self.assertRaises(ModelStreamDeadline):
            gw.complete(system='s', user='u', max_tokens=100)
        self.assertGreaterEqual(time.monotonic() - started, 1.9)

    def test_codegen_at_the_stop_time_ends_the_build_and_contacts_no_other_model(self):
        """bld_32051f17 on the real path: the code call to Opus is still streaming when the build stops. Before the fix
        the router sent the code to Fable with 1 s left; now the build ends as build_timeout and Fable is never asked."""
        from omni_prod.worker_tasks import failure_code
        from omni_prod.build_control import install
        events = []
        jobs = SimpleNamespace(add_event=lambda build_id, kind, message: events.append((kind, message)))
        control = BuildControl(jobs, 'bld_stop', repair_until_seconds=1, stop_at_seconds=1.5)
        gw = _staged_gateway(self.provider.url)
        install(SimpleNamespace(executor=None), gw, control)          # as the worker does
        with self.assertRaises(BuildDeadline) as ctx:
            gw.complete_json(system='s', user='u', task='codegen')
        self.assertIn('בזמן שהמודל עוד ענה', events[-1][1])           # the live log says why (review of #720, A N1)
        self.assertEqual(failure_code(ctx.exception), 'build_timeout')
        self.assertEqual(self.provider.requests, [('claude-opus-5-6', 'other')])
        (record,) = gw.recorder.records
        self.assertEqual((record.task_type, record.model, record.outcome), ('codegen', 'claude-opus-5-6', 'unknown'))
        self.assertIn('ModelStreamDeadline', record.failure_reason)
        self.assertNotIn('fable', ' '.join(e.provider for e in gw.events))


class NoModelIsContactedAfterTheStopTime(unittest.TestCase):
    def test_a_failure_that_ends_after_the_stop_time_is_not_escalated(self):
        """Any failed attempt that returns when the build has no time left ends the build: a next model could not answer
        before the stop. Here a provider that refuses (HTTP 400) only after the stop time; the plan's next model is
        never asked."""
        from omni_prod.model_gateway import ModelHTTPError
        asked = []

        class Late:
            def __init__(self, endpoint):
                self.endpoint, self.last_usage = endpoint, None

            def complete_json(self, **kw):
                asked.append(self.endpoint.model)
                time.sleep(0.5)
                raise ModelHTTPError('model request failed: HTTP 400: bad', status=400)

        control = BuildControl(None, 'bld_late', repair_until_seconds=0.1, stop_at_seconds=0.3)
        gw = _staged_gateway('http://127.0.0.1:9/v1', control)
        gw.gateway_factory = Late
        with self.assertRaises(BuildDeadline):
            gw.complete_json(system='s', user='u', task='codegen')
        self.assertEqual(asked, ['claude-opus-5-6'])


class TheOwnersProgressComesThroughTheRealChain(unittest.TestCase):
    """Review of #720 (reviewer A, S1): the worker's real install, the router with the owner's stage plan, the provider
    gateway and the stream reader, against a loopback provider that thinks with pings for 1.5 s. The owner's build clock
    runs 1000 times faster, so 1.5 s are 1500 s of build time, past the 900 s progress window: only the pings that come
    through the chain (router -> gateway -> reader -> BuildControl.progress) keep the build going."""

    def test_pings_of_a_long_thinking_stream_keep_the_owners_build_going(self):
        from omni_prod.build_control import install
        from omni_prod.queueing import OWNER_BUILD_PROGRESS_WINDOW_SECONDS
        provider = Provider({'claude-opus-5-6': 'think', 'claude-opus-5-5': 'answer', 'claude-fable-5-2': 'answer'})
        self.addCleanup(provider.close)
        t0 = time.monotonic()
        control = BuildControl.owner_staged(None, 'bld_chain', clock=lambda: (time.monotonic() - t0) * 1000.0)
        gw = _staged_gateway(provider.url)
        install(SimpleNamespace(executor=None), gw, control)        # as the worker does
        gw.complete_json(system=_GENERATOR_SYSTEM, user='u', task='codegen')
        self.assertEqual(provider.requests, [('claude-opus-5-6', 'generator')])
        self.assertGreater(control.elapsed(), OWNER_BUILD_PROGRESS_WINDOW_SECONDS)
        self.assertLess(control.since_progress(), OWNER_BUILD_PROGRESS_WINDOW_SECONDS)
        control.checkpoint()                                         # the build goes on


class InMemoryStore:
    def __init__(self):
        self.objects = {}

    def put_bytes(self, key, data):
        self.objects[key] = bytes(data)

    def get_bytes(self, key):
        return self.objects[key]


class PassingChecks:
    def execute(self, *, repository, spec):
        return ExecutionReport('VERSION = 4' in repository.get('app.py', ''), (), 'ok', 1)


class AFailedBuildContinuesFromItsSpec(unittest.TestCase):
    """Brief item 3: the owner retries a failed build from its spec checkpoint (#709, evidence_json.resume_from). The
    retry reads the checkpoint through the manual claim, checks every stored byte, and the engine does not call the
    architecture stage: no Fable request and no attempt written ahead for it (each attempt is its authorization)."""

    def setUp(self):
        self.provider = Provider({'claude-opus-5-6': 'answer', 'claude-opus-5-5': 'answer', 'claude-fable-5-2': 'answer'})
        self.addCleanup(self.provider.close)
        patcher = mock.patch.object(C, 'completed_paid_calls', return_value={'count': 1, 'calls': []})
        patcher.start()
        self.addCleanup(patcher.stop)

    def engine(self, gw):
        return AutonomousProductEngine(architect=ArchitectAgent(TaskTaggedGateway(gw, 'architecture')),
                                       generator=GeneratorAgent(TaskTaggedGateway(gw, 'codegen')),
                                       repairer=RepairAgent(TaskTaggedGateway(gw, 'repair')), executor=PassingChecks(),
                                       max_repair_rounds=2, repair_ceiling=2)

    def test_the_retry_takes_the_spec_from_the_checkpoint_and_fable_is_not_asked_again(self):
        store = InMemoryStore()
        # the failed build: the architecture stage ran (Fable) and its spec checkpoint was written by the real writer
        first = _staged_gateway(self.provider.url)
        source = self.engine(first)
        writer = C.CheckpointWriter(pool=None, build_id='bld_source', epoch=0, store=store, zip_repo=None,
                                    contract_fingerprint='cfp', prompt='a reading list', engine=source,
                                    round_snapshots=[])
        records = []
        source.checkpoint_hook = lambda stage, payload: records.append(writer.record(stage, payload))
        source.build('a reading list')
        spec_record = records[0]
        self.assertEqual(spec_record['stage'], 'spec')
        self.assertEqual(self.provider.requests[0], ('claude-fable-5-2', 'architect'))
        # the retry: a new build whose evidence_json.resume_from names the failed build's checkpoint (investor_app)
        self.provider.requests.clear()
        row = (0, None, None, {'build_id': 'bld_source', 'checkpoint': spec_record})
        pool = SimpleNamespace(connection=lambda: nullcontext(SimpleNamespace(
            execute=lambda *_: SimpleNamespace(fetchone=lambda: row))))
        claim = C.read_claim(pool, 'bld_retry')
        loaded = C.load(C.resume_record(claim), store=store, unzip=None, contract_fingerprint='cfp',
                        build_id=claim['checkpoint_build_id'], prompt='a reading list')
        retry_gw = _staged_gateway(self.provider.url)
        retry = self.engine(retry_gw)
        result = retry.build('a reading list', resume=loaded.resume)
        self.assertEqual(result.status, 'ready')
        self.assertEqual(retry.resumed_from, {'stage': 'spec', 'round': None})
        self.assertEqual(self.provider.requests, [('claude-opus-5-6', 'generator')])
        self.assertEqual([(r.task_type, r.model) for r in retry_gw.recorder.records], [('codegen', 'claude-opus-5-6')])
        self.assertEqual(retry_gw.state.external_calls, 1)


if __name__ == '__main__':
    unittest.main()
