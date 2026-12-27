"""E13 part 3: how long the pictures, clips and music of a build take (evidence `media_calls`).

They do not go through the model gateway, so `model_calls` (metrics.model_call_evidence) says nothing of them. Two places are
timed: one picture asked from Google (providers/google_image._generate) and one paid clip or piece of music
(game_video.bought, from the request to the received file). The worker gives every provider it makes the build's own list
(`watch`); a provider without one, as in the API process, is not timed.

No build buys music today (game_music.open_band has no caller but the sample script); whoever connects it adds its studio to a `watch`.
A picture that a limit stops before its request, or that is already stored, never reaches the timed call: it is in no figure here.

Kept in memory and written with the build's evidence. No prompt, key, address, price or error text is kept. Nothing here
raises into the call it times: a measurement never fails a build and never sends or repeats a request."""
from __future__ import annotations

import functools
import threading
import time

DETAIL = 60             # calls of one kind listed one by one: evidence_export keeps 60 rows of a list. The totals count all of them
KINDS = ('image', 'video', 'music')
OUTCOMES = ('ok', 'refused', 'failed', 'not_ready', 'unknown')
# game_video.VideoError codes -> what became of the request. A code that is not here is 'failed'.
_NOT_SENT = ('held', 'input', 'consent', 'cap', 'no_price', 'spend_disabled')
_CODES = {**dict.fromkeys(_NOT_SENT, 'not_sent'), 'refused': 'refused', 'rate_limited': 'refused', 'unknown_outcome': 'unknown',
          'timeout': 'not_ready', 'stopped': 'not_ready'}


def _outcome(exc, call) -> str:
    if exc is None:
        return 'ok'
    if type(exc.__cause__).__name__ == 'AmbiguousSubmission':          # an EARLIER request of this key has no known end: nothing is sent for it now
        return 'not_sent'
    code = getattr(exc, 'code', None)
    if isinstance(code, str):                       # a clip or music: one of the names of game_video.VideoError
        said = _CODES.get(code, 'failed')
        if said == 'not_sent' and (call['reused'] or call['accepted_ms'] is not None):
            return 'not_ready' if code == 'held' else 'failed'          # it was accepted before this: never "not sent"
        if said == 'not_sent' and call['sent']:         # asked and refused (a rate limit), and stopped while it waited to ask again
            return 'refused'
        return said
    if not call['sent']:                            # a picture refused by us: the spend switch, a key that cannot be sent
        return 'not_sent'
    name = type(exc).__name__
    if name == 'GoogleImageNotTransparent':         # a picture was made, and it cannot be used
        return 'failed'
    if name == 'ProviderRateLimited' or getattr(exc, 'definite', None) is True:
        return 'refused'
    return 'unknown'


class MediaCalls:
    """The media calls of one worker run. Several threads of the build write to it."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.began = clock, clock()
        self.calls, self.not_timed, self.here = [], set(), threading.local()

    def _now(self) -> int:
        return round((self.clock() - self.began) * 1000)

    def begin(self, provider) -> dict:
        kind = getattr(provider, 'kind', 'image')
        call = {'kind': kind, 'provider': str(getattr(provider, 'name', ''))[:80], 'start_ms': self._now(), 'accepted_ms': None,
                'total_ms': None, 'reused': False, 'sent': False, 'outcome': None, 'error': None}
        self.calls.append(call)
        self.here.call = call
        return call

    def end(self, call, exc) -> None:
        call.update(total_ms=self._now() - call['start_ms'], outcome=_outcome(exc, call), error=None if exc is None else type(exc).__name__)

    def evidence(self) -> dict:
        calls, kinds = [dict(c) for c in list(self.calls)], {}
        now = self._now()           # after the copy: no call in it began later than this
        for kind in sorted({c['kind'] for c in calls}):
            mine = [c for c in calls if c['kind'] == kind]
            sent = [c for c in mine if c['outcome'] != 'not_sent']
            kinds[kind] = {'calls': len(sent), 'ms': sum(c['total_ms'] for c in sent if c['total_ms'] is not None),
                           'busy_ms': _busy([(c['start_ms'], now if c['total_ms'] is None else c['start_ms'] + c['total_ms']) for c in sent]),
                           **{o: sum(c['outcome'] == o for c in sent) for o in OUTCOMES}, 'open': sum(c['outcome'] is None for c in sent),
                           'received_again': sum(c['reused'] and c['outcome'] == 'ok' for c in sent), 'not_sent': len(mine) - len(sent),
                           'detail': [{k: v for k, v in c.items() if k not in ('kind', 'sent')} for c in mine[:DETAIL]],
                           'detail_left_out': max(0, len(mine) - DETAIL)}
        return {'version': 1, 'kinds': kinds, 'not_timed': sorted(self.not_timed)}


def _busy(spans) -> int:
    """The time during which at least one of the calls was running: calls made side by side count once."""
    total, end = 0, None
    for a, b in sorted(spans):
        if end is None or a > end:
            total, end = total + b - a, b
        elif b > end:
            total, end = total + b - end, b
    return total


def timed(fn):
    """Times each call of a method of a provider, or of a function whose first argument holds one as `.provider`."""
    @functools.wraps(fn)
    def run(owner, *args, **kwargs):
        calls = call = None
        try:
            provider = getattr(owner, 'provider', owner)
            calls = getattr(provider, 'media_calls', None)
            call = None if calls is None else calls.begin(provider)
        except Exception:           # noqa: BLE001 -- not measured; the call itself goes on
            call = None
        if call is None:
            return fn(owner, *args, **kwargs)
        try:
            result = fn(owner, *args, **kwargs)
        except BaseException as exc:
            _end(calls, call, exc)
            raise
        _end(calls, call, None)
        return result
    run.times_media = True
    return run


def _end(calls, call, exc) -> None:
    try:
        calls.end(call, exc)
    except Exception:               # noqa: BLE001 -- it stays in `open`
        pass


def mark(provider, what: str) -> None:
    """Said from inside a timed call. 'sent': a request leaves now; 'accepted': the provider took it; 'reused': an earlier request of this build was
    found, so nothing is sent."""
    try:
        calls = getattr(provider, 'media_calls', None)
        if calls is not None:
            call = calls.here.call
            call.update({'accepted_ms': calls._now() - call['start_ms']} if what == 'accepted' else {what: True})
    except Exception:               # noqa: BLE001 -- not measured
        pass


def watch(gateway, *things) -> None:
    """Give the build's list (kept on its gateway, which lives exactly as long as the run) to each provider: a provider, something that
    holds one (`.provider`), a capability stage (`.executor.provider_registry`), or None. A provider that has no timed call is named."""
    try:
        calls = getattr(gateway, 'media_calls', None)
        if not isinstance(calls, MediaCalls):
            calls = gateway.media_calls = MediaCalls()
        for thing in things:
            registry = getattr(getattr(thing, 'executor', None), 'provider_registry', None)
            found = list(registry._providers.values()) if registry is not None else [getattr(thing, 'provider', thing)]
            for provider in found:
                if hasattr(provider, 'name'):
                    provider.media_calls = calls
                    if getattr(provider, 'kind', None) not in KINDS and not getattr(getattr(provider, '_generate', None), 'times_media', False):
                        calls.not_timed.add(str(provider.name)[:80])
    except Exception:               # noqa: BLE001 -- not measured
        pass


def watched(gateway, factory):
    """`factory`, whose providers are watched as they are made."""
    def make(*args, **kwargs):
        provider = factory(*args, **kwargs)
        watch(gateway, provider)
        return provider
    return make


def evidence(gateway) -> dict:
    """What the run's evidence says of its media calls. Never raises."""
    try:
        calls = getattr(gateway, 'media_calls', None)
        if not isinstance(calls, MediaCalls):
            return {'version': 1, 'not_measured': 'no media provider of this run was timed'}
        return calls.evidence()
    except Exception as exc:        # noqa: BLE001 -- a measurement never fails a build
        return {'version': 1, 'not_measured': type(exc).__name__}


# ---- the report ------------------------------------------------------------------------------------------------------
_COUNTS = ('calls', 'ms', 'busy_ms', *OUTCOMES, 'open', 'received_again', 'not_sent', 'detail_left_out')


def _kinds(said) -> dict | None:
    """One build's figures per kind when every one of them is a real count, else None."""
    from .metrics import _ms
    kinds = said.get('kinds') if isinstance(said, dict) else None
    if not isinstance(kinds, dict) or not isinstance(said.get('not_timed'), list):
        return None
    for row in kinds.values():
        if not isinstance(row, dict) or not isinstance(row.get('detail'), list) or not all(_ms(row.get(k)) for k in _COUNTS) \
                or not all(isinstance(c, dict) and (c.get('total_ms') is None or _ms(c['total_ms'])) for c in row['detail']):
            return None
    return kinds


def report(builds) -> dict:
    """The media calls of exported builds (one export per build), ready and not ready together, per kind.

    `call_ms`: the median, P95 and P99 of one new call that ended well, over all builds; `left_out`: calls of these
    builds past the first DETAIL of a build, which are only counted, and `slower`: new calls that were not ready while the build waited. Their time is
    longer than what was measured, also when the file was received later by asking again, so the percentiles lean to the fast side by that many. `busy_ms`: over the builds that asked for this kind, the time in which at
    least one call of the kind was running, whatever became of it, so calls made side by side are not added up; a build with a call still open is left out of it.
    A recovered or continued run saw only its own calls, so it is left out of all of these and counted."""
    from .metrics import summarise
    fresh = lambda row, outcome: [c for c in row['detail'] if c.get('outcome') == outcome and not c.get('reused')]                 # noqa: E731
    builds, rows, left_out, not_timed = list(builds), [], 0, 0
    for build in builds:
        timing, kinds = build.get('stage_timing'), _kinds(build.get('media_calls'))
        if kinds is None or not isinstance(timing, dict) or timing.get('partial') is not False:
            left_out += 1
            continue
        rows.append(kinds)
        not_timed += bool(build['media_calls']['not_timed'])
    out = {'builds': len(rows), 'left_out': left_out, 'with_untimed_provider': not_timed, 'kinds': {}}
    for kind in sorted({k for r in rows for k in r}):
        mine = [r[kind] for r in rows if kind in r]
        used = [r for r in mine if r['calls']]
        new_ok = [c['total_ms'] for r in mine for c in fresh(r, 'ok') if c.get('total_ms') is not None]
        slower = sum(len(fresh(r, 'not_ready')) for r in mine)
        out['kinds'][kind] = {**{k: sum(r[k] for r in mine) for k in _COUNTS},
                              'call_ms': {**summarise(new_ok), 'slower': slower, 'left_out': slower + sum(r['detail_left_out'] for r in mine)},
                              'builds_that_asked': len(used),
                              'busy_ms_of_a_build': {**summarise([r['busy_ms'] for r in used if not r['open']]), 'left_out': sum(bool(r['open']) for r in used)}}
    return out
