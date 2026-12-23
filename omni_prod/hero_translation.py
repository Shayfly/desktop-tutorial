"""The hero preview's one-line translation, made on the worker (2026-12-23: the card always said the translation step failed).

The API host has no model catalog (`OMNI_MODEL_CATALOG_JSON` is written to the worker's .env only, infra/worker-host/write-env.sh), so its
`_routed_gateway()` has only the local placeholder model and refuses the call: `no eligible model route`. The intake-worker has the catalog, the
keys and the policy, so the API queues this one call there and waits. ONLY the text goes: the customer's photo is never an argument here, and the
picture is still asked for by the API, as before. The job carries the time the API stops waiting: after it no request is sent to any provider, and
each request's own timeout is cut to what is left, so a slow provider neither starts a second paid route for a customer already told it failed nor
holds the intake queue. The job and its stored result are deleted once read, and its RQ description carries no text. Like the call it replaces,
it has no intake reservation: what bounds it is the worker's model policy and the owner-only gate of the preview.
"""
from __future__ import annotations

import logging
import os
import time

from .image_prompt import ImagePromptError, gateway_translator

JOB = 'omni_prod.hero_translation.rq_translate'
WAIT_SECONDS = 30          # one wait: queueing and the short call (game_english may ask a second time)
MARGIN_SECONDS = 2         # the worker stops this long before the API does, so its answer is read and deleted
JOB_TIMEOUT_SECONDS = 60
KEEP_SECONDS = 120         # a job nobody came back for leaves Redis this soon


def _bounded(gateway, deadline: float):
    """Every request of this gateway ends by `deadline` (epoch seconds) and none starts after it. The check is at the client's transport, so it
    holds for each route AND for each continuation of a cut answer (model_gateway: up to 8 further paid requests on one client). The router and the
    continuation loop read the refusal as that request failing."""
    factory = gateway.gateway_factory

    def make(endpoint):
        client = factory(endpoint)
        send = client._urlopen

        def bounded_send(request, timeout=None):
            left = deadline - time.time()
            if left <= 0:
                raise TimeoutError('the site stopped waiting for this translation')
            return send(request, timeout=left if timeout is None else min(timeout, left))
        client._urlopen = bounded_send
        return client
    gateway.gateway_factory = make
    return gateway


def rq_translate(text: str, rule: str, max_tokens: int, deadline: float) -> dict:
    """RQ entrypoint on the intake queue: the same `gateway_translator` over the worker's `_routed_gateway()`. It answers, it does not raise:
    RQ keeps and logs the arguments of a job that raised, and they are the customer's own words."""
    if os.getenv('OMNI_INTAKE_MODEL') != '1':                  # the switch for paid calls of this worker, as intake.reservation_worker.rq_execute
        return {'ok': False, 'details': ['intake model disabled on the worker']}
    try:
        from .investor_app import _routed_gateway
        english = gateway_translator(_bounded(_routed_gateway(), deadline), rule, max_tokens=max_tokens)(text)
        if time.time() >= deadline:                            # nobody reads it: the customer's words are not written to the result
            return {'ok': False, 'details': ['the translation came after the site stopped waiting']}
        return {'ok': True, 'english': english}
    except ImagePromptError as exc:
        return {'ok': False, 'details': list(getattr(exc, 'details', ()) or (str(exc),))}
    except Exception as exc:  # noqa: BLE001 -- answered by its type only: the message may repeat the text
        logging.getLogger(__name__).error('HERO_TRANSLATION_JOB_FAILED %s', type(exc).__name__)
        return {'ok': False, 'details': [type(exc).__name__]}


def _failed(*details: str) -> ImagePromptError:
    log = logging.getLogger(__name__)
    for line in details:
        log.error('IMAGE_PROMPT_TRANSLATION_FAILED %s', line)       # the line the site's log is searched by
    err = ImagePromptError('the image prompt could not be translated on the worker')
    err.translation_failed, err.details = True, details
    return err


def worker_translator(redis_url: str, rule: str, *, max_tokens: int, wait_seconds: float = WAIT_SECONDS, sleep=time.sleep, clock=time.monotonic):
    """`translate(text) -> english` for `game_hero_preview.preview`: one queued call, a bounded wait, every failure an ImagePromptError."""
    def translate(text: str) -> str:
        from rq.exceptions import InvalidJobOperation, NoSuchJobError
        from rq.results import Result

        from .intake.worker_route import INTAKE_QUEUE
        from .queueing import queue
        status, out = 'gone', None
        try:
            job = queue(redis_url, INTAKE_QUEUE).enqueue(JOB, text, rule, max_tokens, time.time() + wait_seconds - MARGIN_SECONDS,
                                                        job_timeout=JOB_TIMEOUT_SECONDS, ttl=int(wait_seconds) + 10, result_ttl=KEEP_SECONDS,
                                                        failure_ttl=KEEP_SECONDS, description='hero preview translation')
            deadline = clock() + wait_seconds
            try:
                while True:
                    read = job.get_status()                              # one read of Redis per turn
                    status = str(getattr(read, 'value', read))
                    if status in ('finished', 'failed', 'stopped', 'canceled') or clock() >= deadline:
                        break
                    sleep(0.3)
                out = job.return_value(refresh=True) if status == 'finished' else None
                job.delete()
                Result.delete_all(job)                                   # job.delete() leaves the stored result, with the text in English
            except (InvalidJobOperation, NoSuchJobError):                # the job expired unrun: that is "no answer"
                pass
        except Exception as exc:  # noqa: BLE001 -- the queue itself failed: said, never a second route
            raise _failed(f'the worker queue failed: {type(exc).__name__}') from exc
        if not isinstance(out, dict):
            raise _failed(f'no answer from the worker within {wait_seconds:g} s (job {status})')
        if not out.get('ok') or not isinstance(out.get('english'), str):
            raise _failed(*[str(d) for d in out.get('details') or ('no translation in the answer',)])
        return out['english']
    return translate
