"""The hero preview's one-line translation, made on the worker (2026-12-23: the card always said the translation step failed).

The API host has no model catalog (`OMNI_MODEL_CATALOG_JSON` is written to the worker's .env only, infra/worker-host/write-env.sh), so its
`_routed_gateway()` has only the local placeholder model and refuses the call: `no eligible model route`. The intake-worker has the catalog, the
keys and the policy, so the API queues this one call there and waits. ONLY the text goes: the customer's photo is never an argument here, and the
picture is still asked for by the API, as before. The job is deleted as soon as its answer is read, its RQ description carries no text, and a
job the worker did not start in time expires unrun, so it is not paid for after the customer was told it failed.
"""
from __future__ import annotations

import logging
import os
import time

from .image_prompt import ImagePromptError, gateway_translator

JOB = 'omni_prod.hero_translation.rq_translate'
WAIT_SECONDS = 30          # queueing and one short call; the picture still has to fit the request's maxDuration (vercel.json)
JOB_TIMEOUT_SECONDS = 60
KEEP_SECONDS = 120         # a job nobody came back for leaves Redis this soon


def rq_translate(text: str, rule: str, max_tokens: int) -> dict:
    """RQ entrypoint on the intake queue: the same `gateway_translator` over the worker's `_routed_gateway()`. It answers, it does not raise:
    RQ keeps and logs the arguments of a job that raised, and they are the customer's own words."""
    if os.getenv('OMNI_INTAKE_MODEL') != '1':                  # the switch for paid calls of this worker, as intake.reservation_worker.rq_execute
        return {'ok': False, 'details': ['intake model disabled on the worker']}
    try:
        from .investor_app import _routed_gateway
        return {'ok': True, 'english': gateway_translator(_routed_gateway(), rule, max_tokens=max_tokens)(text)}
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
        from .intake.worker_route import INTAKE_QUEUE
        from .queueing import queue
        try:
            job = queue(redis_url, INTAKE_QUEUE).enqueue(JOB, text, rule, max_tokens, job_timeout=JOB_TIMEOUT_SECONDS, ttl=int(wait_seconds),
                                                        result_ttl=KEEP_SECONDS, failure_ttl=KEEP_SECONDS, description='hero preview translation')
            deadline = clock() + wait_seconds
            status = str(getattr(job.get_status(), 'value', job.get_status()))
            while status not in ('finished', 'failed', 'stopped', 'canceled') and clock() < deadline:
                sleep(0.3)
                status = str(getattr(job.get_status(), 'value', job.get_status()))
            out = job.return_value(refresh=True) if status == 'finished' else None
            job.delete()
        except Exception as exc:  # noqa: BLE001 -- the queue itself failed: said, never a second route
            raise _failed(f'the worker queue failed: {type(exc).__name__}') from exc
        if not isinstance(out, dict):
            raise _failed(f'no answer from the worker within {wait_seconds:g} s (job {status})')
        if not out.get('ok') or not isinstance(out.get('english'), str):
            raise _failed(*[str(d) for d in out.get('details') or ('no translation in the answer',)])
        return out['english']
    return translate
