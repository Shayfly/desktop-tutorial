"""THE redaction layer (C27, founder 2026-10-20).

Every text that may carry a credential goes through `redact` before it is logged, stored as evidence or printed:
  * the logging layer: `install_log_redaction()` wraps the log record factory, so EVERY logger (including ones created
    later and third-party ones) emits the redacted message; it is installed by the worker entry point and the API;
  * evidence: evidence_export.redact applies this first, then its own stricter rules for exported files;
  * structured events, the acceptance pipeline and training data call it directly.
C30 found four separate redactors and this one missing Google keys (AIza...), so a Gemini key in a log line was printed.
Not covered: a bare print() of a secret outside these paths.
"""
from __future__ import annotations
import logging
import re

_BEARER = re.compile(r'(?i)(authorization:\s*bearer\s+)([^\s]+)')
_NAMED = re.compile(r'(?i)((?:api[_-]?key|access[_-]?key|secret|password|token)\s*[=:]\s*)([^\s,;]+)')
# The same names as _NAMED, and the *_KEY family, in quoted-key text (JSON, a dict's repr, JSON inside JSON) and in NAME=value
# text. Only a string value: a number, null or true is not a credential. The value ends at the quote it began with, read with
# the escapes of its own depth, or at the end of the text when it was cut, so whole JSON stays JSON. In NAME=value text the family
# needs 8 characters, so a status word (NAME: ok) stays. secrets_private_key is a gate's id (skill_gates G6), not a name.
_KEY_FAMILY = (r'(?:secret|private(?<!(?-i:secrets_private))|signing|encryption|session|service|master|auth|role|admin|anon|review)'
               r'[_-]?key')
# The value after its opening quote: `c` is the escape in front of that quote, `q` the quote. It ends at its own closing quote,
# and only a value without one (cut text) ends where the JSON around it goes on. A quote after more escapes than `c` is inside
# the value, unless a list, an object or another NAME= goes on after it (repr of JSON and JSON of repr differ).
_GOES_ON = (r'\s{0,8}(?:,\s{0,8}(?:(?P=c)["\']|\\{0,8}(?!(?P=q))["\'])'
            r'|[}\])]{1,9}(?!(?P=c)(?P=q))(?:[\s,\\"\']|$)|$'
            r'|(?:(?:[,;]|&&|\\{1,8}[nrt]|-e|--env|export)\s{0,8}){0,3}[\w.-]{1,60}=|,\s{0,8}[\w.-]{1,60}:)')
_CHARACTER = (r'(?:(?P=c)(?P=c)\\(?:\\(?P=c)(?P=q)(?!' + _GOES_ON + r')|\\|(?P=q))'
              r'|(?!(?P=c)(?P=q)|(?<!\\)(?P=q))[^\r\n])')   # a bare quote of that kind ends the string around a cut value
_VALUE = r'(?P<value>(?>' + _CHARACTER + r'+)(?=(?P=c)(?P=q))|(?:%s' + _CHARACTER + ')+)'
_JSON_GOES_ON = r'(?!(?<!\\)"\s{0,4}(?:,\s{0,4}"[\w.-]{0,60}"\s{0,4}:|[}\]]{1,9}\s{0,8}$))'
_KEY_ASSIGNED = r'(?i)(?P<name>(?:(?:api|access)[_-]?key\d{1,3}|' + _KEY_FAMILY + r'(?:[_-]?base)?\d{0,3}|passwd)\s{0,8}[=:]\s{0,8})'
_QUOTED = (re.compile(r'(?i)(?<!\?)(?<!\?\s)(?P<name>(?P<b>\\{0,8})(?P<k>["\'])[\w.-]{0,40}?(?:api[_-]?key|access[_-]?key|' + _KEY_FAMILY
                      + r'|secret|password|passwd|token|authorization|cookie)\d{0,3}(?P=b)(?P=k)\s{0,8}:\s{0,8})'
                      # the name's own escape, or another before the other kind of quote: str({'password': "it's"}) as JSON
                      r'(?P<c>(?P=b)(?=["\'])|\\{0,8}(?=["\'])(?!(?P=k)))(?P<q>["\'])' + _VALUE % _JSON_GOES_ON),
           # it may stand inside a JSON string: a quote with , } or ] after it ends that string, and a cut value too
           re.compile(_KEY_ASSIGNED + r'(?P<c>\\{0,8})(?P<q>["\'])(?!\s{0,8}[,}\]:])'
                      + _VALUE % (_JSON_GOES_ON + r'(?!\\{0,8}["\']$)')))
# The next two are bound methods and not patterns: scripts/changed_files_sane.py reads every pattern here as a credential.
_key_named = re.compile(_KEY_ASSIGNED + r'([^\s,;"\'\\]{8,})').sub
# A sentence about the field ("Password must be at least 8 characters") is what a form or a failed test says, not a value:
# plain words with a space between them, one of them the field's and one a form's, and no more than four digits.
_field_message = re.compile(r'(?i)(?=[^\r\n]{0,200}\b(?:password|token|key|secret)s?\b)(?=[^\r\n]{0,200}\b(?:must|should|cannot|required'
                            r'|invalid|incorrect|wrong|choose|enter|forgot|at least'
                            r'|too short|too long|too common|has expired|be empty|do not match|don\'t match)\b)(?!(?:\D{0,200}\d){5})'
                            r'[a-z]{1,14}(?:\'[a-z]{1,2})?(?:[,.]? (?:[a-z]{1,14}(?:\'[a-z]{1,2})?|\d{1,3}(?:-\d{1,3})?)){2,30}'
                            r'[.!?:]?').fullmatch
_PGURL = re.compile(r'(?i)(postgres(?:ql)?://[^:/\s]+:)([^@\s]+)(@)')
_URL_CREDENTIALS = re.compile(r'(?i)\b([a-z][a-z0-9+.-]*://)([^/\s:@]*):([^@\s/]+)@')   # rediss://:pw@, amqp://u:pw@
_GENERIC_KEY = re.compile(r'\b(?:sk|pk|rk)-[A-Za-z0-9_-]{12,}\b')                        # OpenAI sk-, sk-proj-, sk-ant-
_GOOGLE_KEY = re.compile(r'AIza[0-9A-Za-z_-]{20,}')                                       # Gemini / Google API keys
_PROVIDER_TOKEN = re.compile(r'\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b'
                             r'|\br8_[A-Za-z0-9]{20,}\b')                                 # GitHub, Replicate
# The Stripe and Slack shapes (law 8). NO left boundary: a log line can put a key after any character (a JSON-escaped
# newline, a 24-bit ANSI code, `\x1b[K`, `%2520`, `\u003c`, `_`), and a boundary missed all of those. The prefix plus a body of 16+
# characters is specific enough, and an over-redacted log line does no harm. The strict form, with a boundary, is the
# publish gate in omni_prod/secret_scan.py, where a false hit blocks a customer's site.
# Copies (they cannot import this file): omni_prod/evidence_export.py (single-file run) and omni_prod/secret_scan.py
# (loaded alone by scripts/auto_repair.py; stricter shapes, see there). tests/test_redaction_single_layer.py compares the
# evidence_export copy with these two, flags included.
STRIPE_KEY = re.compile(r'(?:(?:sk|rk)_(?:live|test)|whsec)_[A-Za-z0-9]{16,}')                # secret, restricted, webhook
SLACK_TOKEN = re.compile(r'(?:xox[abceprs]|xapp)-[A-Za-z0-9-]{10,}')                         # bot, user, app, config, refresh, legacy
_PEM = re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----(?:.*?-----END [A-Z ]*PRIVATE KEY-----|.*\Z)', re.DOTALL)  # cut text: to the end
_JWT = re.compile(r'\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]*')
_AWS_KEY = re.compile(r'\b(?:AKIA|ASIA)[0-9A-Z]{16}\b')
_COOKIE = re.compile(r'(?i)\b((?:set-)?cookie:\s*)[^\r\n]+')
_AUTH_OTHER = re.compile(r'(?i)(authorization:\s*(?:basic|digest|token|negotiate|client-id)\s+)[^\s]+')


def _quoted(m: re.Match) -> str:
    if _field_message(m.group('value')):
        return m.group(0)
    return m.group('name') + m.group('c') + m.group('q') + '[REDACTED]'


def redact(text: str) -> str:
    out = text or ''
    out = _PEM.sub('[REDACTED]', out)
    out = _COOKIE.sub(lambda m: m.group(1) + '[REDACTED]', out)
    out = _AUTH_OTHER.sub(lambda m: m.group(1) + '[REDACTED]', out)
    out = _JWT.sub('[REDACTED]', out)
    out = _AWS_KEY.sub('[REDACTED]', out)
    out = _BEARER.sub(lambda m: m.group(1) + '[REDACTED]', out)
    out = _NAMED.sub(lambda m: m.group(1) + '[REDACTED]', out)
    for pattern in _QUOTED:
        out = pattern.sub(_quoted, out)
    out = _PGURL.sub(lambda m: m.group(1) + '[REDACTED]' + m.group(3), out)
    out = _URL_CREDENTIALS.sub(lambda m: m.group(1) + (m.group(2) + ':' if m.group(2) else ':') + '[REDACTED]@', out)
    out = _key_named(lambda m: m.group('name') + '[REDACTED]', out)      # after the URLs: a password in one may hold a comma
    out = _GENERIC_KEY.sub('[REDACTED]', out)
    out = _GOOGLE_KEY.sub('[REDACTED]', out)
    out = _PROVIDER_TOKEN.sub('[REDACTED]', out)
    out = STRIPE_KEY.sub('[REDACTED]', out)
    out = SLACK_TOKEN.sub('[REDACTED]', out)
    return out


_INSTALLED = '_omni_redacting_factory'
WITHHELD = '[log record withheld: redaction failed]'
UNFORMATTABLE = '[log message could not be formatted; arguments withheld] '


def _redact_record(record: logging.LogRecord) -> None:
    """Every text a handler can print from the record, redacted in place: message, traceback, stack."""
    try:
        message = record.getMessage()
    except Exception:                           # broken format string: the raw args never reach a handler
        message = UNFORMATTABLE + str(record.msg)
    record.msg, record.args = redact(message), None
    if record.exc_info:                         # logger.exception / exc_info=True: render the traceback now, redacted
        record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
        record.exc_info = None                  # no formatter can re-render it raw
    elif record.exc_text:
        record.exc_text = redact(record.exc_text)
    if record.stack_info:
        record.stack_info = redact(record.stack_info)


def install_log_redaction() -> None:
    """Redact every log record at creation (idempotent), FAIL-CLOSED (#96).

    The formatted message replaces msg/args, so a %-argument is redacted too; the traceback (exc_info) and stack_info are
    rendered and redacted here, before any handler sees them. If formatting fails, the arguments are dropped. If
    redaction itself fails, the whole record is replaced by WITHHELD: nothing unredacted is ever passed on.
    Not covered: records built without the factory (logging.makeLogRecord, e.g. from a socket) and custom `extra=` fields.
    """
    current = logging.getLogRecordFactory()
    if getattr(current, _INSTALLED, False):
        return

    def factory(*args, **kwargs):
        record = current(*args, **kwargs)
        try:
            _redact_record(record)
        except Exception:                       # the redactor broke: withhold, never pass the raw record on
            record.msg, record.args = WITHHELD, None
            record.exc_info = record.exc_text = record.stack_info = None
        return record
    setattr(factory, _INSTALLED, True)
    logging.setLogRecordFactory(factory)
