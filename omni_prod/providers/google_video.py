"""Google video (gemini-omni-1.2-flash) behind `media.video.generate`: one clip per request, a first frame always given.

The owner 2026-12-22: "מאשר לך תחבר את הוידאו של הגוגל" (games of his account only; the caller is omni_prod/game_video.py).

The API, read on 2026-12-22 in Google's own sources: the cookbook notebook quickstarts/Get_started_Omni.ipynb, the package
google-genai 3.12.0 (google/genai/_gaos/interactions.py and types/interactions/*) and the v1beta discovery document:
  POST /v1beta/interactions            {model, input: [image..., text], response_format: {type: video, duration: "3s".."15s",
                                        resolution: 360p|720p|1080p|4k, aspect_ratio: 16:9|9:16, delivery: uri}}
  GET  /v1beta/interactions/{id}       -> {id, status, steps: [{type: model_output, content: [{type: video, uri | data}]}], usage}
  GET  /v1beta/files/{id}              -> {state: PROCESSING | ACTIVE | FAILED}
  GET  /v1beta/files/{id}:download?alt=media
First + last frame: 3 to 10 seconds. At most 6 reference images. The roles of the pictures are said in words (the notebook: words
first, the `task` field only as a fallback). There is no transparent video in the request.
NOT verified live: `background: true` with this model (the package documents it for every model; the notebook does not use it here),
a last frame together with reference images, and every price below.

Money, fail closed: a price is needed before anything is sent, the kill switches are read before the paid POST, and a row is
written in the durable journal, with the quoted amount, before it (`begin_priced`: the build's one cap is checked in the same
step). Google's interaction id is recorded the moment it arrives, so a crash, a timeout or a repeat RESUMES that interaction and
never pays again. Only the POST costs money; asking for the status and downloading do not.
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import http.client
import json
import re
import threading
import time
import struct
import time
from dataclasses import dataclass
from decimal import Decimal
from urllib import error, parse, request

from ..media_timing import mark
from ..model_policy import SPEND_DISABLED, ModelPolicyViolation, external_spend_enabled
from ..provider_contracts import (CapabilityArtifact, ProviderArtifactPayload, ProviderCapability, ProviderExecutionResult,
                                  ProviderQuote, ProviderTaskHandle, ProviderTaskState)

CAPABILITY = 'media.video.generate'
NAME = 'google_video'
MODEL = 'gemini-omni-1.2-flash'
API_HOST = 'generativelanguage.googleapis.com'
API = f'https://{API_HOST}/v1beta/'
RESOLUTIONS = {'360p': 360, '720p': 720, '1080p': 1080, '4k': 2160}      # the short side of the picture
# The owner 2026-12-22 (relayed by the coordinating session): "עדיף כרגע יצירה אפילו ב-480 או ב-720, מה שיותר זול, אם זה אפשרי. אני מאמין שזה
# יספיק לנו כרגע. אם זה מוזיל, אז עדיף." Google offers no 480p, and 360p is under the range he gave: 720p. A game raises it by one setting,
# OMNI_GAME_VIDEO_RESOLUTION (game_video.video_resolution), without a code change.
DEFAULT_RESOLUTION = '720p'
RATIOS = ('16:9', '9:16')
MIN_SECONDS, MAX_SECONDS, MAX_SECONDS_TO_LAST_FRAME = 3, 15, 10
MAX_REFERENCES = 6
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_PROMPT_BYTES = 16_000
MAX_JSON_BYTES = 200 * 1024 * 1024        # an inline answer carries the whole clip in base64
MAX_VIDEO_BYTES = 128 * 1024 * 1024
POST_TIMEOUT, GET_TIMEOUT = 600, 120
# One step of a caller has one deadline (GoogleVideoProvider.step). An exchange gets what is left of it, never less than these: the answer of the paid request carries the
# only id of the clip, and a finished file that is paid for is worth one download. Both are ESTIMATES, not measured.
POST_FLOOR, GET_FLOOR = 120, 60
ALIVE_EVERY_S = 30                  # while bytes come, the caller is told at most this far apart
BACKOFF_SLICE_S = 5                 # the longest a Stop waits inside the wait of a 429
FILE_WAITS, FILE_WAIT_SECONDS = 30, 5.0


@dataclass(frozen=True)
class VideoPrice:
    """USD per second of finished video. `verified` is True only when the number was read on Google's own price page."""
    usd_per_second: Decimal
    source: str
    read_at: str
    verified: bool


# NOT verified against Google: third-party pages only (Google's price page was not read). A resolution that is not here is
# refused before any request. 360p: the owner 2026-12-24 (a game's clip is carried at 384 px at most, game_motion.CLIP_SIDE).
_THIRD_PARTY = 'https://www.oflight.co.jp/en/columns/gemini-omni-1-2-flash-pricing-video-api-2026'
PRICES = {
    '360p': VideoPrice(Decimal('0.0232'), 'https://quantslant.com/gemini-omni-1-2-flash-pricing/', '2026-12-24', False),
    '720p': VideoPrice(Decimal('0.07'), _THIRD_PARTY, '2026-12-22', False),
    '1080p': VideoPrice(Decimal('0.104'), _THIRD_PARTY, '2026-12-22', False),
    '4k': VideoPrice(Decimal('0.209'), _THIRD_PARTY, '2026-12-22', False),
}
# Added to every quote: an ESTIMATE, not a price. The same pages say text, thinking and input pictures are billed apart from the seconds
# (1.50 USD per million input tokens, 9 USD per million output), so the seconds alone are not a maximum. It only makes the count against
# the caps larger (agreed 2026-12-22).
OVERHEAD_USD = Decimal('0.05')


class NotSent(RuntimeError):
    """The caller's Stop or its time ended the step before a request (the first, or a repeat after a 429) was sent: nothing was charged."""


class GoogleVideoRefused(RuntimeError):
    """A named reason this clip was not made. `definite`: nothing was created or charged, so the same request may be asked again;
    otherwise the request may have been paid for and is never sent again. `data`: the bytes that came and did not pass the check; they are
    never stored as the result, and a caller may keep them."""

    def __init__(self, message: str, *, definite: bool, data: bytes | None = None) -> None:
        super().__init__(message)
        self.definite, self.data = definite, data

    def as_capability_error(self):
        from ..capability_executor import CapabilityOutcomeUnknown, CapabilityProviderFailure
        return (CapabilityProviderFailure if self.definite else CapabilityOutcomeUnknown)(str(self))


class _GoogleRedirect(request.HTTPRedirectHandler):
    """A download may be redirected only to Google's own https hosts. The key follows only to the API's own host (it needs the key there too),
    never to another one, a storage host of Google included."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        to = parse.urlsplit(newurl)
        host = (to.hostname or '').lower()
        if req.get_method() != 'GET' or to.scheme != 'https' or not host.endswith(('.googleapis.com', '.googleusercontent.com')):
            raise GoogleVideoRefused('Google video: a redirect to another host was refused', definite=False)
        onward = request.Request(newurl, headers={'User-Agent': '148AI-google-video/1'}, method='GET')
        key = req.get_header('X-goog-api-key')
        if key and to.netloc.lower() == API_HOST:       # the whole netloc: no other port, no user part
            onward.add_unredirected_header('x-goog-api-key', key)
        return onward


def readiness(env) -> dict:
    if not str(env.get('GEMINI_API_KEY', '')).strip():
        return {'status': 'NOT_CONFIGURED', 'reason': 'Google video configuration is incomplete: GEMINI_API_KEY not set'}
    return {'status': 'PARTIAL', 'reason': 'Configured; generation and price are not live verified'}


def probe_mp4(data: bytes) -> dict:
    """{'seconds', 'width', 'height', 'audio'} read from the file's own boxes (moov/mvhd, trak/tkhd/hdlr). ValueError when the bytes
    are not a readable MP4 with a picture track, or when the file does not reach the end of its last box (a download that was cut). It measures what Google returned; it is not a decoder and proves no frame."""
    def boxes(start, end):
        while start + 8 <= end:
            size, kind = struct.unpack('>I4s', data[start:start + 8])
            head = 8
            if size == 1:
                size, head = struct.unpack('>Q', data[start + 8:start + 16])[0], 16
            elif size == 0:
                size = end - start
            if size < head or start + size > end:
                raise ValueError('a box of the MP4 is cut short')
            yield kind, start + head, start + size
            start += size

    def inside(span, name):
        return next(((a, b) for k, a, b in boxes(*span) if k == name), None)
    try:
        if data[4:8] != b'ftyp':
            raise ValueError('not an MP4 (no ftyp box)')
        whole = list(boxes(0, len(data)))       # to the end of the file: a cut file whose moov came first still reads well up to there
        if not whole or whole[-1][2] != len(data) or not any(kind == b'mdat' for kind, _a, _b in whole):
            raise ValueError('the MP4 is cut short: its pictures are not all there')
        moov = inside((0, len(data)), b'moov')
        mvhd = inside(moov, b'mvhd') if moov else None
        if mvhd is None:
            raise ValueError('the MP4 has no moov/mvhd box')
        a = mvhd[0]
        scale, length = struct.unpack('>IQ', data[a + 20:a + 32]) if data[a] == 1 else struct.unpack('>II', data[a + 12:a + 20])
        size, audio = None, False
        for kind, start, end in boxes(*moov):
            if kind != b'trak':
                continue
            mdia, tkhd = inside((start, end), b'mdia'), inside((start, end), b'tkhd')
            hdlr = inside(mdia, b'hdlr') if mdia else None
            handler = data[hdlr[0] + 8:hdlr[0] + 12] if hdlr else b''
            audio = audio or handler == b'soun'
            if handler == b'vide' and tkhd and size is None:
                w, h = struct.unpack('>II', data[tkhd[1] - 8:tkhd[1]])
                size = (w >> 16, h >> 16)
    except struct.error:
        raise ValueError('a box of the MP4 is cut short') from None
    if size is None or min(size) < 1:
        raise ValueError('the MP4 has no picture track')
    if scale < 1 or length < 1:
        raise ValueError('the MP4 states no length')
    return {'seconds': round(length / scale, 3), 'width': size[0], 'height': size[1], 'audio': audio}


class GoogleVideoProvider:
    name = NAME
    execution_idempotency_namespace = 'google-direct-video'
    paid_external = True
    durable_idempotency = True
    durable_result_retrieval = True
    # What a second kind of media changes (providers/google_music.py): everything about the network, the money and the storage is here, once.
    kind, part, capability, mime, suffix, folder = 'video', 'video', CAPABILITY, 'video/mp4', '.mp4', 'google-video'

    def __init__(self, env, *, journal, artifact_store, urlopen=None, sleep=None):
        if readiness(env)['status'] != 'PARTIAL':
            raise ValueError(readiness(env)['reason'])
        self.env = dict(env)
        from .google_image import api_key
        self.key = api_key(env)         # the one place it is read: sent, and taken out of every text, as this same value
        self.model = self._model()
        self.journal = journal
        self.store = artifact_store
        self.urlopen = urlopen or request.build_opener(_GoogleRedirect()).open
        self.sleep = sleep or time.sleep

    def _model(self) -> str:
        return MODEL

    def capabilities(self):
        return (ProviderCapability(CAPABILITY, ('video/mp4',),
                                   str(self.env.get('OMNI_GOOGLE_VIDEO_COMMERCIAL_USE', '')).lower() == 'true'),)

    def health(self):
        return 'DEGRADED'       # configured; no live probe is claimed

    # ---- what is asked ------------------------------------------------------------------------------------------------
    @staticmethod
    def _picture(value, label):
        """(base64, mime, sha256) of {'mime', 'data' (base64)}; anything else raises."""
        from .image_provider import sniff_image
        if not isinstance(value, dict) or set(value) != {'mime', 'data'}:
            raise ValueError(f"{label} is {{'mime', 'data'}}")
        try:
            raw = base64.b64decode(value['data'], validate=True)
            mime, _w, _h = sniff_image(raw)
        except (TypeError, ValueError):
            raise ValueError(f'{label} is not a PNG, JPEG or WebP image') from None
        if mime != value['mime'] or len(raw) > MAX_IMAGE_BYTES:
            raise ValueError(f'{label} does not match its type or is over {MAX_IMAGE_BYTES} bytes')
        return value['data'], mime, hashlib.sha256(raw).hexdigest()

    def _plan(self, requirement) -> dict:
        """The checked request. Every value is refused here, before a quote and before any call."""
        if requirement.key != CAPABILITY:
            raise LookupError(f'capability {requirement.key} is not supported by {self.name}')
        if requirement.quantity != 1:
            raise ValueError('one clip per request')
        c = requirement.constraints
        known = {'prompt', 'first_frame', 'last_frame', 'references', 'seconds', 'resolution', 'aspect_ratio', 'shows_person', 'consent'}
        if set(c) - known:
            raise ValueError(f'unknown video constraints {sorted(set(c) - known)}')
        text = str(c.get('prompt') or '').strip()
        if not text or len(text.encode('utf-8')) > MAX_PROMPT_BYTES:
            raise ValueError(f'a video needs a description of 1 to {MAX_PROMPT_BYTES} UTF-8 bytes')
        resolution = c.get('resolution', DEFAULT_RESOLUTION)
        if resolution not in RESOLUTIONS:
            raise ValueError(f'video resolution {resolution!r} is not one of {list(RESOLUTIONS)}')
        ratio = c.get('aspect_ratio', '16:9')
        if ratio not in RATIOS:
            raise ValueError(f'video aspect ratio {ratio!r} is not one of {list(RATIOS)}')
        last = c.get('last_frame')
        seconds, longest = c.get('seconds'), MAX_SECONDS if last is None else MAX_SECONDS_TO_LAST_FRAME
        if type(seconds) is not int or not MIN_SECONDS <= seconds <= longest:
            raise ValueError(f'video seconds must be a whole number from {MIN_SECONDS} to {longest}, not {seconds!r}')
        pictures = [self._picture(c.get('first_frame'), 'the first frame')]
        if last is not None:
            pictures.append(self._picture(last, 'the last frame'))
        references = list(c.get('references') or ())
        if len(references) > MAX_REFERENCES:
            raise ValueError(f'at most {MAX_REFERENCES} reference images, not {len(references)}')
        pictures += [self._picture(r, f'reference image {i}') for i, r in enumerate(references, 1)]
        if type(c.get('shows_person')) is not bool:
            raise ValueError('shows_person must be said: True when a picture shows a real person or was drawn from a photo of one, else False')
        if c.get('shows_person') and not str(c.get('consent') or '').strip():
            raise PermissionError('a picture that shows a person is sent to Google only with a recorded consent')
        # the notebook binds each picture to its role in words, by its position
        if last is None:
            roles = 'Use the first image as the literal starting frame.'
        elif pictures[0][2] == pictures[1][2]:
            roles = ('Use the first image as the starting frame and the second image as the ending frame. They are the same picture: '
                     'make one seamless loop that ends exactly where it began.')
        else:
            roles = 'Use the first image as the starting frame and the second image as the ending frame.'
        if references:
            start = len(pictures) - len(references) + 1
            which = f'Image {start} is' if len(references) == 1 else f'Images {start} to {len(pictures)} are'
            roles += f' {which} only a reference for how the character and the objects look; never use a reference as a frame.'
        prompt = f'{roles}\n{text}\nIn a single unbroken scene, no scene cuts. No text overlay on screen.'
        return {'prompt': prompt, 'pictures': pictures, 'seconds': seconds, 'resolution': resolution, 'aspect_ratio': ratio,
                'digest': hashlib.sha256(json.dumps([self.model, prompt, [p[2] for p in pictures], seconds, resolution, ratio]).encode()).hexdigest(),
                'consent': str(c.get('consent'))[:300] if c.get('shows_person') else None}

    def quote(self, requirement):
        plan = self._plan(requirement)
        price = PRICES.get(plan['resolution'])
        if price is None or not price.usd_per_second.is_finite() or price.usd_per_second <= 0 or not price.source.startswith('https://'):
            raise GoogleVideoRefused(f'the price of a {plan["resolution"]} video is unknown: refused before any request', definite=True)
        usd = price.usd_per_second * plan['seconds'] + OVERHEAD_USD
        return ProviderQuote(self.name, CAPABILITY, usd, usd,
                             f'{self.model}:{plan["resolution"]}:{price.usd_per_second}/s:{"verified" if price.verified else "UNVERIFIED"}:'
                             f'{price.source}:{price.read_at}', 'second', Decimal(plan['seconds']))

    # ---- one step of the caller -----------------------------------------------------------------------------------------
    @contextlib.contextmanager
    def step(self, *, deadline=None, clock=time.monotonic, tick=None, may_buy=None):
        """What holds for the requests of this thread until it leaves: every exchange ends by `deadline` (on `clock`) in all, however slowly the bytes come;
        `tick()` is called while they come and returns why the step must end, or None; `tick` and `may_buy` are asked before a request is sent again."""
        limits = self._limits()
        limits.value = (deadline, clock, tick, may_buy)
        try:
            yield
        finally:
            limits.value = None

    def _limits(self):
        return self.__dict__.setdefault('_step', threading.local())

    def _step_now(self):
        return getattr(self._limits(), 'value', None) or (None, time.monotonic, None, None)

    def _why(self) -> str:
        _deadline, _clock, tick, may_buy = self._step_now()
        return (tick() if tick is not None else None) or (may_buy() if may_buy is not None else '') or ''

    def _send_again_after(self, wait: float) -> None:
        deadline, clock, _tick, _may_buy = self._step_now()
        why = self._why() or ('the time of this step ends before the request may be sent again' if deadline is not None and wait and clock() + wait >= deadline else '')
        if why:
            raise NotSent(f'{why}: nothing was sent')

    def _back_off(self, wait: float) -> None:
        """The wait of a 429, in slices when there is a caller to ask: a Stop ends it within one slice."""
        _deadline, _clock, tick, may_buy = self._step_now()
        if tick is None and may_buy is None:
            self.sleep(wait)
            return
        while wait > 0:
            self.sleep(min(wait, BACKOFF_SLICE_S))
            wait -= BACKOFF_SLICE_S
            self._send_again_after(0)

    def _read(self, response, limit: int, timeout: float, method: str) -> bytes:
        """The whole answer within `timeout` seconds IN ALL (a socket timeout is per read: a trickle never ends it)."""
        _deadline, clock, tick, _may_buy = self._step_now()
        read = getattr(response, 'read1', None) or response.read
        end, told, raw = clock() + timeout, clock(), bytearray()
        while len(raw) <= limit:
            piece = read(min(65536, limit + 1 - len(raw)))
            if not piece:
                break
            raw += piece
            now = clock()
            if tick is not None and now - told >= ALIVE_EVERY_S:
                told = now
                if tick() and method != 'POST':          # the answer of the paid request is read to its end: it carries the id of what was paid
                    raise GoogleVideoRefused(f'Google {self.kind} {method} was left when the step ended', definite=False)
            if now >= end:
                raise GoogleVideoRefused(f'Google {self.kind} {method} did not complete in {timeout:.0f} s; ask again with the same key', definite=False)
        return bytes(raw)

    # ---- the network --------------------------------------------------------------------------------------------------
    def _send(self, method, url, *, body=None, limit=MAX_JSON_BYTES) -> bytes:
        """One exchange with Google. HTTPError leaves as it is; a broken connection and an oversized answer are named."""
        headers = {'User-Agent': '148AI-google-video/1'}
        if body is not None:
            headers['Content-Type'] = 'application/json'
        req = request.Request(url, data=body, method=method, headers=headers)
        req.add_unredirected_header('x-goog-api-key', self.key)
        deadline, clock, _tick, _may_buy = self._step_now()
        timeout = POST_TIMEOUT if method == 'POST' else GET_TIMEOUT
        if deadline is not None:
            timeout = min(timeout, max(deadline - clock(), POST_FLOOR if method == 'POST' else GET_FLOOR))
        try:
            with self.urlopen(req, timeout=timeout) as response:
                raw = self._read(response, limit, timeout, method)
                stated = str(response.headers.get('Content-Length') or '')
        except error.HTTPError:
            raise
        except (OSError, http.client.HTTPException) as exc:
            raise GoogleVideoRefused(f'Google {self.kind} {method} did not complete ({type(exc).__name__})', definite=False) from None
        if len(raw) > limit:
            raise GoogleVideoRefused(f'Google {self.kind} answer is over {limit} bytes', definite=False)
        if stated.isdigit() and len(raw) < int(stated):         # read(n) says nothing when the connection closed early
            raise GoogleVideoRefused(f'the answer was cut: {len(raw)} of {stated} bytes came; ask again with the same key', definite=False, data=raw)
        return raw

    def _clean(self, text) -> str:
        """Without the key itself, whatever its shape (the redaction layer knows only some), and only then cut to a length by the caller."""
        from ..secret_redaction import redact
        return redact(str(text).replace(self.key, '[KEY]'))

    def _said(self, exc) -> str:
        """Google's own error message, bounded and redacted; '' when there is none."""
        try:
            return self._clean(json.loads(exc.read(20_000))['error']['message'])[:240]
        except Exception:       # noqa: BLE001 -- an unreadable error body adds nothing; the HTTP code is always reported
            return ''

    def _json(self, raw) -> dict:
        try:
            out = json.loads(raw)
        except ValueError:
            out = None
        if not isinstance(out, dict):
            raise GoogleVideoRefused(f'Google {self.kind} answer was not a JSON object', definite=False)
        return out

    def _get_json(self, path) -> dict:
        try:
            return self._json(self._send('GET', API + path))
        except error.HTTPError as exc:
            raise GoogleVideoRefused(f'Google {self.kind} status could not be read (HTTP {exc.code}) {self._said(exc)}'.strip(), definite=False) from None

    def _body(self, plan) -> dict:
        """What is asked, as Google documents it."""
        return {'model': self.model, 'store': True, 'background': True,
                'input': [{'type': 'image', 'data': d, 'mime_type': m} for d, m, _s in plan['pictures']] + [{'type': 'text', 'text': plan['prompt']}],
                'response_format': {'type': 'video', 'duration': f'{plan["seconds"]}s', 'resolution': plan['resolution'],
                                    'aspect_ratio': plan['aspect_ratio'], 'delivery': 'uri'}}

    def _create(self, plan) -> dict:
        """The ONE paid request. Repeated only when Google refused it before creating anything: a 429 (bounded backoff), and once
        without `background` when a 400 names that field."""
        from . import image_provider as ip
        body = self._body(plan)
        attempt, waited = 0, 0.0
        while True:
            self._send_again_after(0)           # before EVERY send, the first and each repeat: the caller's Stop and its time
            if not external_spend_enabled(self.env):
                raise ModelPolicyViolation(SPEND_DISABLED)
            attempt += 1
            mark(self, 'sent')
            try:
                return self._json(self._send('POST', API + 'interactions', body=json.dumps(body).encode()))
            except error.HTTPError as exc:
                said = self._said(exc)
                if exc.code == 400 and 'background' in said.lower() and 'background' in body:
                    del body['background']
                    continue
                if exc.code == 429:
                    after = ip.parse_retry_after_seconds(exc.headers.get('Retry-After') if exc.headers else None)
                    wait = max(float(after), 1.0) if after is not None else ip.RATE_LIMIT_BACKOFF_SECONDS * 2 ** (attempt - 1)
                    if attempt >= ip.RATE_LIMIT_ATTEMPTS or waited + wait > ip.RATE_LIMIT_BUDGET_SECONDS:
                        raise ip.ProviderRateLimited(f'Google {self.kind} rate limited (HTTP 429: quota) after {attempt} tries. {said}'.strip(),
                                                     retry_after_seconds=after) from None
                    self._send_again_after(wait)
                    self._back_off(wait)
                    waited += wait
                    continue
                # 408, 409 and 425: the request may have been taken, so they are not a definite refusal
                definite = 400 <= exc.code < 500 and exc.code not in (408, 409, 425)
                raise GoogleVideoRefused(f'Google {"refused" if definite else "failed"} the {self.kind} request (HTTP {exc.code}) {said}'.strip()
                                         + ('' if definite else '; whether it was charged is unknown, so it is not sent again'), definite=definite) from None

    # ---- the provider contract ---------------------------------------------------------------------------------------
    def _prefix(self, key) -> str:
        return f'provider-results/{self.folder}/' + hashlib.sha256((self.name + '\0' + key).encode()).hexdigest() + '/'

    def _stored(self, name):
        from ..media_store import _absent
        try:
            return self.store.get_bytes(name)
        except Exception as exc:        # noqa: BLE001 -- only "absent" is an answer; anything else is a storage failure and is raised
            if isinstance(exc, (KeyError, FileNotFoundError)) or _absent(exc):
                return None
            raise

    def _put(self, name, data) -> None:
        if self._stored(name) is None:      # the store is immutable: the same bytes are not written twice
            self.store.put_bytes(name, data)

    def _asked(self, plan) -> dict:
        """What is kept beside the paid request, to know later what was asked."""
        return {'seconds': plan['seconds'], 'resolution': plan['resolution'], 'pictures_sha256': [p[2] for p in plan['pictures']], 'consent': plan['consent']}

    def submit(self, requirement, *, idempotency_key):
        from .image_provider import AmbiguousSubmission, ProviderRateLimited
        if not isinstance(idempotency_key, str) or not idempotency_key.strip():
            raise ValueError(f'a nonempty {self.kind} idempotency key is required')
        if self.store is None or not getattr(self.journal, 'durable', False) or not callable(getattr(self.journal, 'begin_priced', None)):
            raise RuntimeError(f'Google {self.kind} needs durable storage and a durable journal that checks the money cap')
        plan, quote = self._plan(requirement), self.quote(requirement)
        prefix = self._prefix(idempotency_key)
        if self.journal.find(idempotency_key) is None:
            if not external_spend_enabled(self.env):
                raise ModelPolicyViolation(SPEND_DISABLED)
            self._put(prefix + 'request-' + plan['digest'] + '.json', json.dumps(
                {'quoted_usd': str(quote.maximum_cost_usd), 'pricing': quote.pricing_version, **self._asked(plan)}).encode())
        record = self.journal.begin_priced(idempotency_key, provider=self.name, usd=quote.maximum_cost_usd)
        if record.preexisting:
            if self._stored(prefix + 'request-' + plan['digest'] + '.json') is None:
                raise ValueError(f'{self.kind} idempotency key reused for a different request')
            if not record.provider_task_id:
                raise AmbiguousSubmission(f'a previous Google {self.kind} request may have been paid for and its id is unknown: not sent again')
            return ProviderTaskHandle(self.name, record.provider_task_id, requirement.id, idempotency_key)
        try:
            answer = self._create(plan)
        except NotSent:
            self.journal.clear(idempotency_key)         # nothing was created: no row, no money
            raise
        except GoogleVideoRefused as exc:
            if exc.definite:
                self.journal.clear(idempotency_key)
            raise exc.as_capability_error() from None
        except (ProviderRateLimited, ModelPolicyViolation):
            self.journal.clear(idempotency_key)         # refused before anything was created
            raise
        task = answer.get('id')
        if not isinstance(task, str) or not task.strip() or len(task) > 1024:
            raise GoogleVideoRefused(f'Google accepted the {self.kind} request without an id; it may have been charged and is not sent again',
                                     definite=False).as_capability_error()
        self.journal.record_task(idempotency_key, task)
        self._arrived(prefix, plan, answer)
        return ProviderTaskHandle(self.name, task, requirement.id, idempotency_key)

    def _arrived(self, prefix, plan, answer) -> None:
        """The answer of the paid request, once its id is recorded. A clip comes later, so there is nothing to keep yet."""

    def stored(self, idempotency_key: str):
        """The handle of the clip this key already paid for, WHATEVER request made it, or None. Nothing is sent. A key whose request
        left without an answer raises AmbiguousSubmission."""
        from .image_provider import AmbiguousSubmission
        record = self.journal.find(idempotency_key)
        if record is None:
            return None
        if not record.provider_task_id:
            raise AmbiguousSubmission(f'a previous Google {self.kind} request may have been paid for and its id is unknown: not sent again')
        return ProviderTaskHandle(self.name, record.provider_task_id, 'stored', idempotency_key)

    def _check(self, handle) -> str:
        record = self.journal.find(handle.idempotency_key)
        if handle.provider != self.name or record is None or record.provider_task_id != handle.provider_task_id:
            raise ValueError(f'Google {self.kind} handle does not match the journal')
        return self._prefix(handle.idempotency_key)

    def _interaction(self, handle) -> dict:
        return self._get_json('interactions/' + parse.quote(handle.provider_task_id, safe=''))

    def poll(self, handle):
        prefix = self._check(handle)
        if self._stored(prefix + 'manifest.json') is not None:
            return ProviderTaskState('SUCCEEDED', 1.0)
        answer = self._interaction(handle)
        status = answer.get('status')
        if status == 'completed':
            return ProviderTaskState('SUCCEEDED', 1.0)
        if status in ('queued', 'in_progress'):
            return ProviderTaskState('QUEUED' if status == 'queued' else 'RUNNING')
        said = '; '.join(str(e.get('message')) for e in answer.get('errors') or [] if isinstance(e, dict) and e.get('message'))
        return ProviderTaskState('CANCELLED' if status == 'cancelled' else 'FAILED', error_code=str(status)[:60],
                                 error_message=self._clean(said)[:300] or f'Google ended the {self.kind} as {str(status)[:60]}')

    def _download(self, video) -> bytes:
        if video.get('data'):
            try:
                return base64.b64decode(video['data'], validate=True)
            except (TypeError, ValueError):
                raise GoogleVideoRefused(f'Google returned a {self.kind} that could not be read', definite=False) from None
        found = re.fullmatch(r'https://generativelanguage\.googleapis\.com/(?:download/)?v1beta/files/([a-z0-9-]{1,64})(?::download)?(?:\?alt=media)?',
                             str(video.get('uri') or ''))
        if not found:       # the key is sent only to this one address
            raise GoogleVideoRefused(f'Google returned a {self.kind} at an address that is not its file service', definite=False)
        path = 'files/' + found[1]
        for _ in range(FILE_WAITS):
            state = self._get_json(path).get('state')
            if state == 'FAILED':
                raise GoogleVideoRefused(f'Google could not finish the {self.kind} file', definite=False)
            if state != 'PROCESSING':
                break
            deadline, clock, tick, _may_buy = self._step_now()
            if (tick is not None and tick()) or (deadline is not None and clock() >= deadline):
                raise GoogleVideoRefused(f'the {self.kind} file is still being processed; ask again with the same key (nothing is paid again)', definite=False)
            self.sleep(FILE_WAIT_SECONDS)
        else:
            raise GoogleVideoRefused(f'the {self.kind} file is still being processed; ask again with the same key (nothing is paid again)', definite=False)
        try:
            return self._send('GET', API + path + ':download?alt=media', limit=MAX_VIDEO_BYTES)
        except error.HTTPError as exc:
            raise GoogleVideoRefused(f'the finished {self.kind} could not be downloaded (HTTP {exc.code}); ask again with the same key '
                                     '(nothing is paid again)', definite=False) from None

    def _facts(self, data) -> dict:
        """Measured in the file itself. ValueError when it is not whole or not what was asked for."""
        return probe_mp4(data)

    def _keep(self, prefix, answer) -> bytes:
        """The finished file of an answer, checked and stored with its manifest; the manifest's bytes."""
        found = [part for step in answer.get('steps') or [] if isinstance(step, dict) and step.get('type') == 'model_output'
                 for part in step.get('content') or [] if isinstance(part, dict) and part.get('type') == self.part]
        if not found:
            raise GoogleVideoRefused(f'Google finished without a {self.kind} (a safety block looks like this)', definite=False)
        data = self._download(found[-1])
        try:
            facts = self._facts(data)
        except ValueError as exc:
            raise GoogleVideoRefused(f'Google returned a file that is not a usable {self.suffix[1:].upper()}: {exc}', definite=False, data=data) from None
        sha = hashlib.sha256(data).hexdigest()
        self._put(prefix + sha + self.suffix, data)
        raw = json.dumps({**facts, 'facts': facts, 'sha256': sha, 'model': self.model, 'usage': answer.get('usage') or {}}).encode()
        self._put(prefix + 'manifest.json', raw)
        return raw

    def collect(self, handle):
        """The file, from our own storage when it is there, else downloaded once and stored. A failure here never costs a second request."""
        prefix = self._check(handle)
        raw = self._stored(prefix + 'manifest.json')
        if raw is None:
            answer = self._interaction(handle)
            if answer.get('status') != 'completed':
                raise RuntimeError(f'the Google {self.kind} is not finished ({str(answer.get("status"))[:60]})')
            raw = self._keep(prefix, answer)
        manifest = json.loads(raw)
        name = prefix + manifest['sha256'] + self.suffix
        data = self._stored(name)
        if data is None or hashlib.sha256(data).hexdigest() != manifest['sha256']:
            raise RuntimeError(f'the stored Google {self.kind} is missing or damaged')
        facts = manifest['facts'] if 'facts' in manifest else {k: manifest[k] for k in ('seconds', 'width', 'height', 'audio')}      # a clip stored before 2026-12-23; the facts are also written flat, for the code of then after a rollback
        provenance = {'provider': 'google', 'model': manifest['model'], 'source': 'direct Google API', 'request_id': handle.provider_task_id}
        return ProviderExecutionResult(
            (CapabilityArtifact(name, self.mime, manifest['sha256'], len(data), self.name, self.capability, facts, provenance),),
            None, manifest['usage'], {'model': manifest['model'], 'cost_basis': 'provider_cost_not_reported'},
            (ProviderArtifactPayload(self.mime, data, ('clip' if self.kind == 'video' else self.kind) + self.suffix, facts, provenance),))

    def cancel(self, handle):
        return None         # nothing here promises that a cancelled clip is not charged, so none is claimed
