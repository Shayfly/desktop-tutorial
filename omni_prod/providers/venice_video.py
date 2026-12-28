"""Venice video (minimax-h3-max-turbo-image-to-video) behind `media.video.generate`: a TRIAL on the characters of a game.

The owner 2026-12-27: MiniMax video through Venice, a small trial on one character on green screen. Chosen only by
OMNI_MEDIA_PROVIDER_VIDEO=venice_video (game_video.open_studio), which infra/worker-host/write-env.sh writes unless an operator set
it (the owner 2026-12-27: all video; 2026-12-28: up to 10 USD a build); the owner-only gate (OMNI_GAME_VIDEO=owner) is the same. The money, journal and storage rules are GoogleVideoProvider's; the network is the
one Venice client (providers/venice.py, VENICE_API_KEY1).

Read in Venice's documentation (docs.venice.ai, 2026-12-27), NOT verified by any live call: POST /video/quote, /video/queue,
/video/retrieve; 480P; 5s; `image_url` as a data URL; no aspect_ratio (the clip takes the picture's shape). No end frame is
sent: the model is not documented to take one. So a game's moving backgrounds are not asked here: game_video.open_studio gives them to
Google, in the same journal and under the same cap (the owner 2026-12-27).
"""
from __future__ import annotations

import base64
import hashlib
import json
import time
from decimal import Decimal, InvalidOperation

from ..provider_contracts import (CapabilityArtifact, ProviderArtifactPayload, ProviderCapability, ProviderExecutionResult,
                                  ProviderQuote, ProviderTaskState)
from .google_video import CAPABILITY, GET_FLOOR, MAX_PROMPT_BYTES, POST_FLOOR, GoogleVideoProvider, GoogleVideoRefused, NotSent, VideoPrice
from .venice import VeniceBudget, VeniceClient, VeniceKeyMissing

NAME = 'venice_video'
MODEL = 'minimax-h3-max-turbo-image-to-video'
RESOLUTION, API_RESOLUTION, SECONDS = '480p', '480P', 5          # the lowest resolution and the shortest clip of the model
MAX_PROMPT_CHARS = 2500                                          # Venice's default limit of a prompt
# The trial: the hero's motions first (these, then the rest of his), then the other characters', and both caps are counted from the durable
# journal (all attempts of a build together).
TRIAL_MOTIONS = ('walk', 'run', 'strike-a', 'strike-b', 'idle')
USD_PER_SECOND = Decimal('0.03')                                 # the list price: 0.15 USD a clip of 5 seconds (the live quote is what is charged against the cap)
TRIAL_MAX_USD = Decimal('10.00')                                 # the owner 2026-12-28 ("תעשה תקרה של $10. בוא נבדוק"): up to 10 USD of video a build (3 USD before, 2026-12-27)
TRIAL_MAX_CLIPS = int(TRIAL_MAX_USD // (USD_PER_SECOND * SECONDS))          # the number of clips follows the money: 66
CLIPS_ON_PAGE_MAX = 20          # motions of a game without a roster that also carry their MP4 (one <video> element each on the phone); the others play their strip, which is carried anyway
QUOTE_TIMEOUT, QUEUE_TIMEOUT, RETRIEVE_TIMEOUT = 60, 120, 120
# the queue answers that say nothing was created: the request was rejected before a job existed
REFUSED_AT_QUEUE = (400, 401, 402, 403, 404, 413, 415, 422, 429)


class VeniceVideoProvider(GoogleVideoProvider):
    name = NAME
    execution_idempotency_namespace = 'venice-video'
    folder = 'venice-video'
    vendor = 'Venice'
    resolution = RESOLUTION
    clip_seconds = SECONDS
    sides = {RESOLUTION: 480}
    trial_motions = TRIAL_MOTIONS
    trial_limits = (TRIAL_MAX_CLIPS, TRIAL_MAX_USD)
    clips_on_page = CLIPS_ON_PAGE_MAX
    clip_price = VideoPrice(USD_PER_SECOND, 'https://api.venice.ai/api/v1/video/quote', '2026-12-27', True)

    def __init__(self, env, *, journal, artifact_store, urlopen=None, sleep=None):
        self.env = dict(env)
        try:
            self.client, self.missing = VeniceClient(env, budget=VeniceBudget(Decimal('0'), Decimal('0'))), ''      # no chat through this one
        except VeniceKeyMissing as exc:          # the characters are not asked, each with this reason; the build and its moving backgrounds go on
            self.client, self.missing = None, str(exc)
        self.model = MODEL
        self.journal = journal
        self.store = artifact_store
        self.urlopen = urlopen
        self.sleep = sleep or time.sleep

    def capabilities(self):
        return (ProviderCapability(CAPABILITY, ('video/mp4',), False),)

    # ---- what is asked ------------------------------------------------------------------------------------------------
    def _plan(self, requirement) -> dict:
        if requirement.key != CAPABILITY:
            raise LookupError(f'capability {requirement.key} is not supported by {self.name}')
        if requirement.quantity != 1:
            raise ValueError('one clip per request')
        c = requirement.constraints
        unknown = set(c) - {'prompt', 'first_frame', 'references', 'seconds', 'resolution', 'aspect_ratio', 'shows_person', 'consent'}
        if unknown:
            raise ValueError(f'the Venice trial does not send {sorted(unknown)}')
        if c.get('references'):
            raise ValueError('the Venice trial sends no reference pictures')
        text = str(c.get('prompt') or '').strip()
        prompt = f'{text}\nIn a single unbroken scene, no scene cuts. No text overlay on screen.'
        if not text or len(prompt) > MAX_PROMPT_CHARS or len(prompt.encode('utf-8')) > MAX_PROMPT_BYTES:
            raise ValueError(f'a Venice video needs a description of 1 to {MAX_PROMPT_CHARS} characters, this one has {len(prompt)}')
        if c.get('resolution') != RESOLUTION or c.get('seconds') != SECONDS:
            raise ValueError(f'the Venice trial asks {SECONDS} seconds at {RESOLUTION} only, not {c.get("seconds")!r} at {c.get("resolution")!r}')
        first = self._picture(c.get('first_frame'), 'the first frame')
        if type(c.get('shows_person')) is not bool:
            raise ValueError('shows_person must be said: True when a picture shows a real person or was drawn from a photo of one, else False')
        if c.get('shows_person') and not str(c.get('consent') or '').strip():
            raise PermissionError('a picture that shows a person is sent to Venice only with a recorded consent')
        return {'prompt': prompt, 'pictures': [first], 'seconds': SECONDS, 'resolution': RESOLUTION,
                'digest': hashlib.sha256(json.dumps([self.model, prompt, first[2], SECONDS, RESOLUTION]).encode()).hexdigest(),
                'consent': str(c.get('consent'))[:300] if c.get('shows_person') else None}

    def _call(self, method, url, body, timeout, *, auth=True, floor=GET_FLOOR):
        if self.client is None:
            raise GoogleVideoRefused(f'{self.missing}: nothing was sent to Venice', definite=True)
        deadline, clock, _tick, _may_buy = self._step_now()
        if deadline is not None:                                     # what is left of the step, never under the floor (as GoogleVideoProvider)
            timeout = min(timeout, max(floor, deadline - clock()))
        return self.client.media(method, url, body, timeout=timeout, urlopen=self.urlopen, auth=auth)

    def _words(self, data) -> str:
        said = data.get('error') or data.get('message') if isinstance(data, dict) else None
        text = str(said or '')
        return (text.replace(self.client._key, '***'))[:300]

    def quote(self, requirement):
        plan = self._plan(requirement)
        body = {'model': self.model, 'duration': f'{SECONDS}s', 'resolution': API_RESOLUTION}
        try:
            status, data = self._call('POST', '/video/quote', body, QUOTE_TIMEOUT)
            if status != 200:
                raise ValueError(f'HTTP {status} {self._words(data)}')
            usd = Decimal(str(data['quote']))
            if isinstance(data['quote'], bool) or not usd.is_finite() or usd <= 0:
                raise ValueError(f'the quote is {data["quote"]!r}')
        except (OSError, ValueError, KeyError, InvalidOperation) as exc:
            raise GoogleVideoRefused(f'Venice gave no price for the video, nothing was queued ({type(exc).__name__}: {exc})'[:400], definite=True) from None
        return ProviderQuote(self.name, CAPABILITY, usd, usd, f'{self.model}:{API_RESOLUTION}:{SECONDS}s:POST /video/quote', 'clip', Decimal(1))

    # ---- the paid request ----------------------------------------------------------------------------------------------
    def _create(self, plan) -> dict:
        why = self._why()
        if why:
            raise NotSent(f'{why}: nothing was sent')
        data64, mime, _sha = plan['pictures'][0]
        body = {'model': self.model, 'prompt': plan['prompt'], 'duration': f'{SECONDS}s', 'resolution': API_RESOLUTION,
                'image_url': f'data:{mime};base64,{data64}'}
        try:
            status, data = self._call('POST', '/video/queue', body, QUEUE_TIMEOUT, floor=POST_FLOOR)          # ONCE: never sent again here
        except OSError as exc:
            raise GoogleVideoRefused(f'the Venice queue request did not complete ({type(exc).__name__}): it may have been paid for and is not sent again',
                                     definite=False) from None
        if status != 200:
            definite = status in REFUSED_AT_QUEUE
            raise GoogleVideoRefused(f'Venice {"refused" if definite else "failed"} the video request (HTTP {status}) {self._words(data)}'.strip(),
                                     definite=definite)
        return {'id': data.get('queue_id'), 'download_url': data.get('download_url')}

    def _arrived(self, prefix, plan, answer) -> None:
        if answer.get('download_url'):
            self._put(prefix + 'download.json', json.dumps({'url': answer['download_url']}).encode())

    def submit(self, requirement, *, idempotency_key):
        return self._said_of_venice(super().submit, requirement, idempotency_key=idempotency_key)

    def stored(self, idempotency_key: str):
        return self._said_of_venice(super().stored, idempotency_key)

    @staticmethod
    def _said_of_venice(call, *args, **kwargs):
        """The inherited money rules name Google in their messages."""
        from .image_provider import AmbiguousSubmission
        try:
            return call(*args, **kwargs)
        except AmbiguousSubmission as exc:
            raise AmbiguousSubmission(str(exc).replace('Google', 'Venice')) from None

    # ---- the answer ------------------------------------------------------------------------------------------------------
    def poll(self, handle):
        prefix = self._check(handle)
        if self._stored(prefix + 'manifest.json') is not None:
            return ProviderTaskState('SUCCEEDED', 1.0)
        try:
            status, data = self._call('POST', '/video/retrieve', {'model': self.model, 'queue_id': handle.provider_task_id}, RETRIEVE_TIMEOUT)
        except OSError as exc:
            raise GoogleVideoRefused(f'the Venice video status could not be read ({type(exc).__name__})', definite=False) from None
        if status == 200 and isinstance(data, bytes):
            self._keep_bytes(prefix, data)
            return ProviderTaskState('SUCCEEDED', 1.0)
        if status == 200 and data.get('status') == 'PROCESSING':
            return ProviderTaskState('RUNNING')
        if status == 200 and data.get('status') == 'COMPLETED':
            self._keep_bytes(prefix, self._by_link(prefix))
            return ProviderTaskState('SUCCEEDED', 1.0)
        final = isinstance(data, dict) and 'credits_refunded' in data or status in (400, 404, 422, 500)
        said = f'HTTP {status} {self._words(data)}'.strip()
        if isinstance(data, dict) and 'credits_refunded' in data:
            said += f' (credits_refunded: {data["credits_refunded"]})'
        if final:
            return ProviderTaskState('FAILED', error_code=f'http_{status}', error_message=said[:300])
        raise GoogleVideoRefused(f'the Venice video status could not be read ({said})', definite=False)

    def _by_link(self, prefix) -> bytes:
        raw = self._stored(prefix + 'download.json')
        if raw is None:
            raise GoogleVideoRefused('Venice says the video is completed and gave neither the file nor a link to it', definite=False)
        try:
            status, data = self._call('GET', json.loads(raw)['url'], None, RETRIEVE_TIMEOUT, auth=False)
        except OSError as exc:
            raise GoogleVideoRefused(f'the finished video could not be downloaded ({type(exc).__name__})', definite=False) from None
        if status != 200 or not isinstance(data, bytes):
            raise GoogleVideoRefused(f'the finished video could not be downloaded (HTTP {status})', definite=False)
        return data

    def _keep_bytes(self, prefix, data) -> None:
        try:
            facts = self._facts(data)
        except ValueError as exc:
            raise GoogleVideoRefused(f'Venice returned a file that is not a usable MP4: {exc}', definite=False, data=data) from None
        sha = hashlib.sha256(data).hexdigest()
        self._put(prefix + sha + self.suffix, data)
        self._put(prefix + 'manifest.json', json.dumps({'facts': facts, 'sha256': sha, 'model': self.model}).encode())

    def collect(self, handle):
        prefix = self._check(handle)
        if self._stored(prefix + 'manifest.json') is None and self.poll(handle).status != 'SUCCEEDED':
            raise RuntimeError('the Venice video is not finished')
        manifest = json.loads(self._stored(prefix + 'manifest.json'))
        name = prefix + manifest['sha256'] + self.suffix
        data = self._stored(name)
        if data is None or hashlib.sha256(data).hexdigest() != manifest['sha256']:
            raise RuntimeError('the stored Venice video is missing or damaged')
        facts = manifest['facts']
        provenance = {'provider': 'venice', 'model': manifest['model'], 'source': 'Venice API', 'request_id': handle.provider_task_id}
        return ProviderExecutionResult(
            (CapabilityArtifact(name, self.mime, manifest['sha256'], len(data), self.name, self.capability, facts, provenance),),
            None, {}, {'model': manifest['model'], 'cost_basis': 'provider_cost_not_reported'},
            (ProviderArtifactPayload(self.mime, data, 'clip' + self.suffix, facts, provenance),))
