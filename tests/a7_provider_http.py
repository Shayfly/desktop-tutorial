"""Shared fixture of the A7 port tests: the worker's own model gateway, with only the provider's HTTP endpoint faked.

* production_gateway(): model_runtime_config.ModelRuntimeConfig.from_env over the worker's own catalog file
  (infra/worker-host/model-catalog.json), then RoutedModelGateway constructed exactly as
  investor_app._model_gateway_and_executor does (investor_app itself is not imported: it needs fastapi). The default
  gateway_factory, the real OpenAICompatibleGateway, builds every request.
* ProviderHttp: replaces urllib.request.urlopen, the lowest layer OpenAICompatibleGateway calls. It records the host and
  the model each request names, and answers in the provider's own response shape (OpenAI chat/completions or the
  Anthropic Messages API). A model listed in `broken` answers prose instead of JSON (ModelJSONRejected upstream).

Nothing here reaches a network or a paid model. The keys are the literal 'fixture-only'.
"""
from __future__ import annotations

import json
import os
from contextlib import contextmanager
from pathlib import Path
from unittest import mock
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
CATALOG_TEXT = (ROOT / 'infra' / 'worker-host' / 'model-catalog.json').read_text(encoding='utf-8')
KEYS = {row['api_key_env']: 'fixture-only' for row in json.loads(CATALOG_TEXT)}
IMAGE = b'\xff\xd8\xff\xe0' + b'0' * 64            # a JPEG header: the gateway sends it as image/jpeg
GEMINI_HOST = 'generativelanguage.googleapis.com'
# One answer every A7 reviewer accepts: the design critic (a dict), the G-APPLE reviewers (findings list, and the
# brand reviewer's category_marks).
ANSWER = {'score': 90, 'summary': 'ok', 'findings': [], 'category_marks': ['the business name']}
WORKER_ENV = {'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1', 'OMNI_EXTERNAL_BUDGET_USD': '2',
              'OMNI_EXTERNAL_CALLS_PER_BUILD': '40', 'OMNI_MODEL_TRANSIENT_RETRIES': '0'}
UNSET = ('OMNI_LOCAL_MODEL_URL', 'OMNI_EXTERNAL_MODELS_JSON', 'OMNI_MODEL_ONLY', 'OMNI_MODEL_TASK_MIN_QUALITY',
         'OMNI_MODEL_MIN_QUALITY', 'OMNI_MODEL_ROUTING')


class _Response:
    headers: dict = {}

    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode('utf-8')

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class ProviderHttp:
    def __init__(self, answer: dict | None = None, broken=(), broken_hosts=(), answers: dict | None = None):
        self.answer = ANSWER if answer is None else answer
        self.answers = dict(answers or {})                    # model -> its own answer (else `answer`)
        self.broken = set(broken)                             # models that answer prose
        self.broken_hosts = set(broken_hosts)                 # every model behind these hosts answers prose
        self.calls: list[tuple[str, str, bool]] = []          # (host, model, images were sent)

    def __call__(self, req, timeout=None):
        body = json.loads(req.data.decode('utf-8'))
        model = body['model']
        host = urlsplit(req.full_url).hostname
        images = any(isinstance(m.get('content'), list) for m in body['messages'])
        self.calls.append((host, model, images))
        prose = model in self.broken or host in self.broken_hosts
        text = 'Here is my review in prose.' if prose else json.dumps(self.answers.get(model, self.answer))
        if req.full_url.endswith('/messages'):
            return _Response({'model': model, 'content': [{'type': 'text', 'text': text}], 'stop_reason': 'end_turn',
                              'usage': {'input_tokens': 900, 'output_tokens': 40}})
        return _Response({'model': model, 'choices': [{'message': {'content': text}, 'finish_reason': 'stop'}],
                          'usage': {'prompt_tokens': 900, 'completion_tokens': 40}})

    @property
    def models(self) -> list[str]:
        return [model for _, model, _ in self.calls]

    @contextmanager
    def serving(self):
        with mock.patch('omni_prod.model_gateway.request.urlopen', self):
            yield self


def production_gateway(*, primary=None, fallback=(), env=None, extra_rows=()):
    """The worker's RoutedModelGateway over its own catalog file. `primary`/`fallback` add configured routes (the
    investor_app constructor passes them from OMNI_LOCAL_MODEL_URL / OMNI_EXTERNAL_MODELS_JSON); `extra_rows` adds
    catalog rows after the file's own (said in each test that uses it)."""
    from omni_prod.model_runtime_config import ModelRuntimeConfig
    from omni_prod.routed_gateway import RoutedModelGateway
    catalog = json.dumps(json.loads(CATALOG_TEXT) + list(extra_rows)) if extra_rows else CATALOG_TEXT
    patch = {**KEYS, **WORKER_ENV, 'OMNI_MODEL_CATALOG_JSON': catalog, **(env or {})}
    with mock.patch.dict(os.environ, patch):
        for name in UNSET:
            if name not in (env or {}):
                os.environ.pop(name, None)
        cfg = ModelRuntimeConfig.from_env()
        return RoutedModelGateway(primary=primary, fallback=tuple(fallback), ranked=cfg.catalog,
                                  routing_policy=cfg.routing, policy=cfg.policy, health=None)


@contextmanager
def a7_flag(value: str | None):
    """OMNI_VISUAL_REVIEW_GEMINI for the duration (None: unset), with the G-APPLE gate in its default mode."""
    with mock.patch.dict(os.environ, {}):
        os.environ.pop('OMNI_VISUAL_REVIEW_GEMINI', None)
        os.environ.pop('OMNI_GATE_APPLE', None)
        if value is not None:
            os.environ['OMNI_VISUAL_REVIEW_GEMINI'] = value
        yield


def task_types(gateway) -> list[str]:
    return [r.task_type for r in gateway.recorder.records]
