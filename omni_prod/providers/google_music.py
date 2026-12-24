"""Google music (lyria-4) behind `media.music.generate`: one instrumental piece per request. For games of the owner's account only
(the owner 2026-12-22: "כן ... ואת כל השדרוגים, כל המוזיקה למשחקים"); the caller is omni_prod/game_music.py.

The network, the journal, the one cap, the storage and the promise never to pay twice are GoogleVideoProvider's: this class says only
what is different about music. Read on 2026-12-22 in Google's own sources (the cookbook notebook quickstarts/Get_started_Lyria.ipynb and
google-genai 3.12.0): POST /v1beta/interactions {model: lyria-4, input: text, response_format: {type: audio, mime_type: audio/wav}};
about 45 seconds to 5 minutes, 48 kHz stereo 16-bit; paid tier only; no `system_instruction`. The notebook gets the file inside the
answer itself, so a finished answer is kept the moment it arrives.
NOT verified live: `background: true` with this model (without it the request is sent once more, as for video), the price below, and
that our key may use the model. Google's terms for commercial use were NOT read (game_music.music_enabled holds a build until they are)."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import struct
from decimal import Decimal

from ..provider_contracts import ProviderCapability, ProviderQuote
from .google_video import GoogleVideoProvider, GoogleVideoRefused, VideoPrice as Price

log = logging.getLogger(__name__)
CAPABILITY = 'media.music.generate'
NAME = 'google_music'
MODEL = 'lyria-4'
MAX_PROMPT_BYTES = 4_000
# USD per piece, whatever its length. The number stands in Google's own notebook; Google's price page was not read, so it is not verified.
PRICES = {MODEL: Price(Decimal('0.10'), 'https://raw.githubusercontent.com/google-gemini/cookbook/main/quickstarts/Get_started_Lyria.ipynb',
                       '2026-12-22', False)}
# The second wall: game_music writes every request from closed lists, and a text that points at someone's work is refused here as well.
BORROWED = re.compile(r"\b(?:in the style of|style of|sounds? like|similar to|inspired by|reminiscent of|cover of|remix of|theme from|soundtrack (?:of|from)"
                      r"|music from|lyrics?)\b|בסגנון|בהשראת|כמו השיר", re.I)


def probe_wav(data: bytes) -> dict:
    """{'seconds', 'sample_rate', 'channels'} from the file's own chunks. ValueError when it is not a whole 16-bit PCM WAV."""
    if data[:4] != b'RIFF' or data[8:12] != b'WAVE':
        raise ValueError('not a WAV')
    at, form = 12, None
    while at + 8 <= len(data):
        name, size = struct.unpack('<4sI', data[at:at + 8])
        start = at + 8
        if name == b'fmt ' and size >= 16 and start + 16 <= len(data):
            form = struct.unpack('<HHIIHH', data[start:start + 16])
        if name == b'data':
            if form is None or form[0] not in (1, 0xFFFE) or form[1] not in (1, 2) or form[2] < 8000 or form[5] != 16:
                raise ValueError('not 16-bit PCM in one or two channels')
            if size == 0xFFFFFFFF:          # a stream that did not know its length: up to the end of the file
                size = len(data) - start
            if start + size > len(data):
                raise ValueError('the WAV is cut short')
            seconds = size / (form[2] * form[1] * 2)
            if seconds < 1:
                raise ValueError('the WAV holds less than a second')
            return {'seconds': round(seconds, 3), 'sample_rate': form[2], 'channels': form[1]}
        at = start + size + (size & 1)
    raise ValueError('the WAV has no sound in it')


class GoogleMusicProvider(GoogleVideoProvider):
    name = NAME
    execution_idempotency_namespace = 'google-direct-music'
    kind, part, capability, mime, suffix, folder = 'music', 'audio', CAPABILITY, 'audio/wav', '.wav', 'google-music'

    def _model(self) -> str:
        return MODEL

    def capabilities(self):
        return (ProviderCapability(CAPABILITY, (self.mime,), commercial_use(self.env)),)

    def _plan(self, requirement) -> dict:
        if requirement.key != CAPABILITY:
            raise LookupError(f'capability {requirement.key} is not supported by {self.name}')
        if requirement.quantity != 1:
            raise ValueError('one piece per request')
        if set(requirement.constraints) != {'prompt'}:
            raise ValueError(f"music is asked with 'prompt' only, not {sorted(requirement.constraints)}")
        text = str(requirement.constraints['prompt'] or '').strip()
        if not text or len(text.encode('utf-8')) > MAX_PROMPT_BYTES:
            raise ValueError(f'a piece needs a description of 1 to {MAX_PROMPT_BYTES} UTF-8 bytes')
        found = BORROWED.search(text)
        if found:
            raise ValueError(f'a piece is described by its own sound, never by an artist, a song, a game or words to sing: {found[0]!r}')
        text += '\nInstrumental only, no vocals.'
        return {'prompt': text, 'digest': hashlib.sha256(json.dumps([self.model, text]).encode()).hexdigest()}

    def quote(self, requirement):
        self._plan(requirement)
        price = PRICES.get(self.model)
        if price is None or not price.usd_per_second.is_finite() or price.usd_per_second <= 0 or not price.source.startswith('https://'):
            raise GoogleVideoRefused(f'the price of a piece from {self.model} is unknown: refused before any request', definite=True)
        usd = price.usd_per_second          # of the piece: this model is not billed by the second
        return ProviderQuote(self.name, CAPABILITY, usd, usd,
                             f'{self.model}:{usd}/piece:{"verified" if price.verified else "UNVERIFIED"}:{price.source}:{price.read_at}', 'piece', Decimal(1))

    def _body(self, plan) -> dict:
        return {'model': self.model, 'store': True, 'background': True, 'input': plan['prompt'],
                'response_format': {'type': 'audio', 'mime_type': self.mime}}

    def _asked(self, plan) -> dict:
        return {'prompt': plan['prompt']}

    def _arrived(self, prefix, plan, answer) -> None:
        try:
            self._put(prefix + 'asked.json', json.dumps(self._asked(plan)).encode())
        except Exception as exc:        # noqa: BLE001 -- the piece is paid for and its id recorded: a failure here must not hide it
            log.warning('GOOGLE_MUSIC_ASKED_NOT_KEPT %s', type(exc).__name__)
        if answer.get('status') != 'completed':
            return
        try:
            self._keep(prefix, answer)
        except GoogleVideoRefused:
            pass            # the id is recorded: collect asks for the same piece again, free, and says what is wrong with it

    def asked(self, idempotency_key: str, now) -> str | None:
        """The text of the request that was paid for under this key, whatever is asked `now` (a requirement). When it was not kept: the present text,
        if its own request file, written before the payment, is there. None when neither is."""
        prefix = self._prefix(idempotency_key)
        raw = self._stored(prefix + 'asked.json') or self._stored(prefix + 'request-' + self._plan(now)['digest'] + '.json')
        return None if raw is None else json.loads(raw)['prompt']

    def _facts(self, data) -> dict:
        return probe_wav(data)


def commercial_use(env) -> bool:
    """True only when the owner has read Google's terms and said so; anything but true, false or nothing raises."""
    raw = str(env.get('OMNI_GOOGLE_MUSIC_COMMERCIAL_USE') or 'false').strip().lower()
    if raw not in ('true', 'false'):
        raise ValueError(f'OMNI_GOOGLE_MUSIC_COMMERCIAL_USE must be true or false, not {raw!r}')
    return raw == 'true'
