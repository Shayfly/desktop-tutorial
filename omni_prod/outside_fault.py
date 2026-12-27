"""Did a build or a picture fail for something that says nothing about the game? Asked where the exception is in hand, not from its words: a real outage is mostly a subclass
(psycopg's AdminShutdown, botocore's EndpointConnectionError) and its name is on no list. game_free/kept_answer.py counts only the other faults against the game that was written.

A cap of pictures or of their money is outside too. It is of the whole chain of builds and holds also what an outage used up, and the next game is asked under the same one: writing
the game again pays for its code and meets the same wall (game_free/kept_answer.py says it whole)."""
from __future__ import annotations

import http.client

KEY_REFUSED = tuple(f'Google refused the image request (HTTP {code}' for code in ('401', '402', '403', '404', '400, API_KEY_INVALID'))
NOT_SET_UP = ('GEMINI_API_KEY is ', 'A transparent image was asked and OMNI_GOOGLE_IMAGE_TRANSPARENT_MODEL is not set')          # our own settings (google_image.py)
CAP = ' USD cap of '
# Google answered, with a picture that cannot be used. It may have been charged, so its type is the one of an outage, but it may come of what was asked: bounded, like any fault we do not know
ANSWERED_BADLY = ('Google returned ', 'Google image response exceeds', 'Google image MIME')


def _types() -> tuple:
    from .capability_executor import CapabilityOutcomeUnknown
    from .model_gateway import ModelGatewayError
    from .providers.image_provider import AmbiguousSubmission, ProviderRateLimited, SubmissionCapReached
    from .verification_verdict import control_exceptions
    out = [*control_exceptions(), ModelGatewayError, CapabilityOutcomeUnknown, AmbiguousSubmission, ProviderRateLimited, SubmissionCapReached,
           ConnectionError, TimeoutError, http.client.HTTPException]
    try:
        import psycopg
        out += [psycopg.OperationalError, psycopg.InterfaceError]          # not DataError: text the database cannot hold is the game's own
    except ImportError:
        pass
    try:
        from botocore.exceptions import BotoCoreError, ClientError
        out += [BotoCoreError, ClientError]
    except ImportError:
        pass
    return tuple(out)


def outside(exc: BaseException | None) -> bool:
    """The error itself, or the one it was raised from (`raise ... from`)."""
    types, seen = _types(), 0
    while exc is not None and seen < 5:
        if str(exc).startswith(ANSWERED_BADLY):
            return False
        # a system error with its number (DNS, TLS, a disk); an OSError without one is a picture that cannot be read, a missing file is ours
        if isinstance(exc, types) or (isinstance(exc, OSError) and exc.errno is not None and not isinstance(exc, FileNotFoundError)) or getattr(exc, 'definite', None) is False:
            return True
        if str(exc).startswith(KEY_REFUSED + NOT_SET_UP) or CAP in str(exc) or type(exc).__name__ == 'URLError':
            return True
        exc, seen = exc.__cause__, seen + 1
    return False
