"""One shared rule for a model answer that stopped at its output limit (owner order 2026-11-29).

The owner: no agent or model call may ever fail because of an output length limit; a build or conversation must never
stop for it. This module is the single place that knows
  * which finish reasons mean "cut at the output limit" (`is_truncated_reason`),
  * how a cut answer is continued (`CONTINUE_USER`, `stitch`), and
  * the bound on that loop (`max_continuations`, 8 by default; an unknown value raises, CLAUDE.md section 3).
The loop itself runs in the model client (model_gateway.OpenAICompatibleGateway.complete), the one place that sees the
raw text before it is parsed. Every continuation is a real provider call: the routed gateway authorizes it against the
build's dollar budget and writes it to the attempt ledger (routed_gateway._ContinuationLedger), so its cost is MEASURED.
No dollar cap is changed here; a continuation the budget refuses ends the loop (MODEL_OUTPUT_TRUNCATED_FINAL).

Log markers (loud, grep-able): MODEL_OUTPUT_CONTINUED (each continuation call), MODEL_OUTPUT_TRUNCATED_FINAL (the answer is
still cut when the loop stops, with the reason)."""
from __future__ import annotations

import logging
import os

_LOG = logging.getLogger(__name__)

DEFAULT_MAX_CONTINUATIONS = 8
ENV_MAX = 'OMNI_MODEL_MAX_CONTINUATIONS'
# OpenAI-compatible 'length'; Anthropic 'max_tokens'; Gemini-native 'MAX_TOKENS'; OpenAI Responses 'max_output_tokens'.
TRUNCATED_REASONS = frozenset({'length', 'max_tokens', 'max_output_tokens'})
CONTINUE_USER = ('Your previous answer was cut off by the output limit. Continue it from exactly the character where it '
                 'stopped. Do not repeat anything already written, do not restart, add no preface and no code fence; '
                 'write only the missing rest of the same answer, in the same format.')
_OVERLAP_MAX = 400          # characters of the earlier tail searched for a repeated beginning
_OVERLAP_MIN = 12           # a shorter coincidence is not a repetition


class ContinuationRefused(Exception):
    """The money or the ledger said no to one more call (budget / call limit): the loop stops, the answer stays cut."""


def max_continuations(env=None) -> int:
    raw = (env if env is not None else os.environ).get(ENV_MAX)
    if raw is None or not str(raw).strip():
        return DEFAULT_MAX_CONTINUATIONS
    try:
        value = int(str(raw).strip())
    except ValueError:
        raise ValueError(f'{ENV_MAX} must be an integer 0..64, got {raw!r}') from None
    if not 0 <= value <= 64:
        raise ValueError(f'{ENV_MAX} must be an integer 0..64, got {raw!r}')
    return value


def is_truncated_reason(reason) -> bool:
    return isinstance(reason, str) and reason.strip().lower() in TRUNCATED_REASONS


def json_is_unfinished(text: str) -> bool:
    """True when `text` opens a JSON object/array it never closes (or ends inside a string): an answer cut mid-way even
    though the provider said 'stop'. A complete document, prose, or an unbalanced closer is False."""
    depth, in_str, esc, opened = 0, False, False, False
    for ch in text or '':
        if in_str:
            if esc:
                esc = False
            elif ch == '\\':
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in '{[':
            depth += 1
            opened = True
        elif ch in '}]':
            depth -= 1
    return opened and (depth > 0 or in_str)


def stitch(so_far: str, addition: str) -> str:
    """Join a continuation to the text before it. A model sometimes starts the continuation with the last words it
    already wrote; the longest such repeated beginning (at least _OVERLAP_MIN characters) is dropped once."""
    addition = addition or ''
    tail = so_far[-_OVERLAP_MAX:]
    for size in range(min(len(tail), len(addition)), _OVERLAP_MIN - 1, -1):
        if tail.endswith(addition[:size]):
            return so_far + addition[size:]
    return so_far + addition


def log_continued(model: str, n: int, bound: int, chars: int, reason) -> None:
    _LOG.warning('MODEL_OUTPUT_CONTINUED model=%s continuation=%s/%s chars_so_far=%s finish_reason=%s',
                 model, n, bound, chars, reason)


def log_truncated_final(model: str, continuations: int, bound: int, chars: int, reason, why: str) -> None:
    _LOG.error('MODEL_OUTPUT_TRUNCATED_FINAL model=%s continuations=%s/%s chars=%s finish_reason=%s why=%s',
               model, continuations, bound, chars, reason, why)


# The customer's own words are never cut to fit a prompt (owner order 2026-11-29). The only bound left is a safety
# ceiling far above any brief: 60,000 characters (~15-30k tokens), well inside every catalogued model's context window.
CUSTOMER_TEXT_CHARS = 60_000


def customer_text(text, *, where: str) -> tuple[str, dict | None]:
    """The customer's words for a prompt: whole up to CUSTOMER_TEXT_CHARS. Beyond that ceiling the cut is LOUD (review of
    #639, F4: it was a silent slice): a CUSTOMER_TEXT_CUT error line naming the place, the original and the kept length,
    and a note ({'where', 'original_chars', 'kept_chars'}) the caller puts in its evidence. None when nothing was cut."""
    if not isinstance(where, str) or not where.strip():
        raise ValueError('customer_text needs the place it bounds (where=...), so a cut can be traced')
    text = text or ''
    if len(text) <= CUSTOMER_TEXT_CHARS:
        return text, None
    note = {'where': where, 'original_chars': len(text), 'kept_chars': CUSTOMER_TEXT_CHARS}
    _LOG.error('CUSTOMER_TEXT_CUT where=%s original_chars=%s kept_chars=%s', where, len(text), CUSTOMER_TEXT_CHARS)
    return text[:CUSTOMER_TEXT_CHARS], note
