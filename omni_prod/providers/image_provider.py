"""M5 Task 9: one real, configurable image provider behind ``media.image.generate``.

Deliberately minimal: image generation only (product icon / logo / brand
visual for a generated Web/SaaS product). Audio, voice and 3D remain
NOT_CONFIGURED here; no media factory is built.

Protocol: a prediction-job HTTP API (as used by several hosted inference
services):

  POST {base}{submit_path}            {"input": {...}, "model"|"version": ...} -> {"id", "status"}
  GET  {base}/predictions/{id}        -> {"status", "output", "error", "metrics", ...}
  POST {base}/predictions/{id}/cancel

Provider identity, endpoint, model, price and licence live only in
configuration; the canonical capability key stays vendor-neutral.

Durability and spend safety:

* ``quote`` uses operator-configured per-image estimate/maximum prices with a
  named price source. No price -> NOT_CONFIGURED (never a guessed price).
* A durable submission journal records INTENT before the paid POST and the
  provider task id right after. Resubmitting the same idempotency key returns
  the recorded task. If a crash left INTENT without a task id, the adapter
  either resubmits with a provider-honoured idempotency header (only when the
  operator declares one) or raises ``AmbiguousSubmission`` -- it never blindly
  pays twice.
* Results are retrievable by provider task id from a fresh process.
* Output bytes are size-limited, MIME-sniffed (PNG/JPEG/WebP), checksummed and
  carry provenance; the executor re-verifies before storing.
* ``actual_cost_usd`` is the provider's explicit cost field or None.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import hashlib
import json
import logging
import os
import struct
import time
from typing import Any, Callable, Mapping
from urllib import error, parse, request

from ..capabilities import CapabilityRequirement
from ..infrastructure_contracts import validate_secret_reference
from ..provider_contracts import (
    ProviderArtifactPayload,
    ProviderCapability,
    ProviderExecutionResult,
    ProviderQuote,
    ProviderTaskHandle,
    ProviderTaskState,
)
from ..provider_router import parse_retry_after_seconds
from ..provider_usage import _cost
from ..safe_fetch import SafeFetcher, UnsafeURL

_LOG = logging.getLogger(__name__)
CAPABILITY_KEY = "media.image.generate"
OPTIONAL_MEDIA_KEYS = ("media.audio.tts", "media.audio.sfx", "media.audio.music", "media.3d.mesh.generate")
_FORMATS = {"png": "image/png", "jpeg": "image/jpeg", "jpg": "image/jpeg", "webp": "image/webp"}
# A 429 on submit is transient (production 2026-12-02: "replicate rate limited submit" stopped an owner build with
# $9.92 of credit). The submit waits Retry-After (else 2, 4, 8 s) and asks again: at most this many tries, and never more
# than this many seconds of waiting in all; a limit that outlasts them raises ProviderRateLimited as before.
RATE_LIMIT_ATTEMPTS = 4
RATE_LIMIT_BUDGET_SECONDS = 60.0
RATE_LIMIT_BACKOFF_SECONDS = 2.0
# Replicate models whose input has no num_outputs (one image per prediction).
_SINGLE_OUTPUT_MODELS = ("black-forest-labs/flux-1.1-pro",)
_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
EXTRA_INPUTS = ("megapixels", "go_fast", "size", "style")


class ProviderRateLimited(RuntimeError):
    def __init__(self, message: str, *, retry_after_seconds: int | None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class ImageProviderNotConfigured(RuntimeError):
    """OMNI_GOOGLE_IMAGE_MODEL is set but the Google image provider cannot run (key missing, unsupported model)."""


class AmbiguousSubmission(RuntimeError):
    """A previous paid submit may have reached the provider; refusing to pay twice."""


def _clean(env: Mapping[str, str], name: str) -> str:
    return str(env.get(name, "") or "").strip()


def _decimal(value: str) -> Decimal | None:
    try:
        amount = Decimal(value)
    except Exception:
        return None
    return amount if amount.is_finite() and amount >= 0 else None


def _output_hosts(value: str) -> tuple[str, ...]:
    if not value.strip():
        return ()
    return tuple(h.strip().lower() for h in value.split(","))   # blanks kept: set = configured


@dataclass(frozen=True)
class ImageProviderConfig:
    name: str = "image-provider"
    base_url: str = ""
    api_key_ref: str = ""
    model: str = ""
    version: str = ""
    submit_path: str = "/predictions"
    output_format: str = "png"
    idempotency_header: str = ""
    commercial_use: bool = False
    license: str = ""
    estimated_usd_per_image: Decimal | None = None
    maximum_usd_per_image: Decimal | None = None
    price_source: str = ""
    # Michael 2026-11-13: "output" when the model is billed per output image (FLUX), anything else when not.
    # Only an "output" model gets a computed_from_usage cost (measured outputs x the versioned price) -- never actual.
    billing_unit: str = ""
    max_bytes: int = 20 * 1024 * 1024
    timeout_seconds: float = 60.0
    output_hosts: tuple[str, ...] = ()

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "ImageProviderConfig":
        env = os.environ if env is None else env
        from .replicate_connection import image_environment
        env = image_environment(env)
        fmt = (_clean(env, "OMNI_IMAGE_PROVIDER_OUTPUT_FORMAT") or "png").lower()
        return cls(
            name=_clean(env, "OMNI_IMAGE_PROVIDER_NAME") or "image-provider",
            base_url=_clean(env, "OMNI_IMAGE_PROVIDER_BASE_URL").rstrip("/"),
            api_key_ref=_clean(env, "OMNI_IMAGE_PROVIDER_API_KEY_REF"),
            model=_clean(env, "OMNI_IMAGE_PROVIDER_MODEL"),
            version=_clean(env, "OMNI_IMAGE_PROVIDER_VERSION"),
            submit_path=_clean(env, "OMNI_IMAGE_PROVIDER_SUBMIT_PATH") or "/predictions",
            output_format=fmt if fmt in _FORMATS else "png",
            idempotency_header=_clean(env, "OMNI_IMAGE_PROVIDER_IDEMPOTENCY_HEADER"),
            commercial_use=_clean(env, "OMNI_IMAGE_PROVIDER_COMMERCIAL_USE").lower() in {"1", "true", "yes"},
            license=_clean(env, "OMNI_IMAGE_PROVIDER_LICENSE"),
            estimated_usd_per_image=_decimal(_clean(env, "OMNI_IMAGE_PROVIDER_ESTIMATED_USD_PER_IMAGE")),
            maximum_usd_per_image=_decimal(_clean(env, "OMNI_IMAGE_PROVIDER_MAXIMUM_USD_PER_IMAGE")),
            price_source=_clean(env, "OMNI_IMAGE_PROVIDER_PRICE_SOURCE"),
            billing_unit=_clean(env, "OMNI_IMAGE_PROVIDER_BILLING_UNIT").lower(),
            max_bytes=int(_clean(env, "OMNI_IMAGE_PROVIDER_MAX_BYTES") or 20 * 1024 * 1024),
            # #324: entries are validated by safe_fetch._allowlist; a set-but-malformed value (" , ", "=") stays a
            # configured list and allows nothing -- it never silently becomes "no allowlist".
            output_hosts=_output_hosts(_clean(env, "OMNI_IMAGE_PROVIDER_OUTPUT_HOSTS")),
        )

    @property
    def price_known(self) -> bool:
        """A per-image maximum with a named source. The owner 2026-11-26: without one the provider still runs; its
        cost is recorded as unknown (an 'unpriced:' quote), never as 0 and never as a refusal."""
        return self.maximum_usd_per_image is not None and bool(self.price_source)

    def status(self) -> tuple[str, str]:
        missing = [name for name, value in (
            ("OMNI_IMAGE_PROVIDER_BASE_URL", self.base_url),
            ("OMNI_IMAGE_PROVIDER_API_KEY_REF", self.api_key_ref),
            ("OMNI_IMAGE_PROVIDER_MODEL", self.model),
        ) if not value]
        if missing:
            return "NOT_CONFIGURED", "missing " + ", ".join(missing)
        try:
            validate_secret_reference(self.api_key_ref)
        except ValueError:
            return "BLOCKED", "OMNI_IMAGE_PROVIDER_API_KEY_REF must be an env:/vault: reference, not a key"
        if not self.base_url.startswith("https://"):
            return "BLOCKED", "OMNI_IMAGE_PROVIDER_BASE_URL must be https"
        if not self.price_known:
            unset = [name for name, value in (("OMNI_IMAGE_PROVIDER_MAXIMUM_USD_PER_IMAGE", self.maximum_usd_per_image),
                                              ("OMNI_IMAGE_PROVIDER_PRICE_SOURCE", self.price_source)) if not value]
            return "PARTIAL", ("configured without a price (missing " + ", ".join(unset) + "): images are made and "
                               "their cost is recorded as unknown; LIVE only after a verified artifact")
        estimated = self.estimated_usd_per_image if self.estimated_usd_per_image is not None else self.maximum_usd_per_image
        if estimated > self.maximum_usd_per_image:
            return "BLOCKED", "estimated price exceeds maximum price"
        return "PARTIAL", "configured; LIVE only after a real generation produced a verified artifact"


def computed_from_usage(config: "ImageProviderConfig", *, outputs: int, status) -> dict:
    """Michael 2026-11-13 (COST_MODEL.md): a cost COMPUTED from measured usage -- the outputs the provider reported
    times the versioned per-output price -- for a model billed per output only. It is not actual_cost_usd (the
    provider reports no per-prediction cost), it is labelled computed_from_usage and carries its price version."""
    unit = config.estimated_usd_per_image
    if not config.price_known:      # no price with a source: nothing is computed (the cost stays unknown, never guessed)
        return {}
    if (config.billing_unit != "output" or unit is None or unit != config.maximum_usd_per_image
            or status != "succeeded" or outputs <= 0):
        return {}
    return {"cost_basis": "computed_from_usage", "computed_cost_usd": str(unit * outputs),
            "unit_price_usd": str(unit), "billing_unit": "output", "price_source": config.price_source}


# --------------------------------------------------------------------------
# Durable submission journal
# --------------------------------------------------------------------------

@dataclass(frozen=True)
class SubmissionRecord:
    idempotency_key: str
    provider: str
    state: str
    provider_task_id: str | None
    preexisting: bool


class SubmissionCapReached(RuntimeError):
    """A capped begin (CappedJournal) found the cap of its prefix already used: no row was written and nothing is sent."""


def _like_prefix(prefix: str) -> str:
    """A LIKE pattern matching exactly the keys that start with `prefix` (its own % _ and backslash escaped)."""
    return prefix.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


class MemorySubmissionJournal:
    """Process-local journal (tests only). Production uses PostgresSubmissionJournal."""

    durable = False

    def __init__(self) -> None:
        import threading
        self._rows: dict[str, dict] = {}
        self._lock = threading.Lock()

    def keys_with_prefix(self, prefix: str) -> set:
        with self._lock:
            return {k for k in self._rows if k.startswith(prefix)}

    def begin_capped(self, idempotency_key: str, *, provider: str, prefix: str, cap: int) -> SubmissionRecord:
        """begin(), refused with SubmissionCapReached when `cap` other keys of `prefix` are already written: the count and the
        write are one step under the journal's lock, so two workers of one build cannot both take the last slot."""
        with self._lock:
            if idempotency_key not in self._rows and sum(1 for k in self._rows if k.startswith(prefix)) >= cap:
                raise SubmissionCapReached(f'{cap} submissions of {prefix!r} are already in the journal')
            return self._begin(idempotency_key, provider=provider)

    def find(self, key):
        row = self._rows.get(key)
        return None if row is None else SubmissionRecord(key, row['provider'], row['state'], row['provider_task_id'], True)

    def begin_admitted(self, prefix: str, admit, *, provider: str) -> SubmissionRecord:
        """begin() of the key that `admit` returns for the keys already written under `prefix`; an exception of `admit` writes nothing.
        The reading and the write are one step under the journal's lock."""
        with self._lock:
            return self._begin(admit({k for k in self._rows if k.startswith(prefix)}), provider=provider)

    def begin(self, idempotency_key: str, *, provider: str) -> SubmissionRecord:
        with self._lock:
            return self._begin(idempotency_key, provider=provider)

    def _begin(self, idempotency_key: str, *, provider: str) -> SubmissionRecord:
        row = self._rows.get(idempotency_key)
        if row is None:
            self._rows[idempotency_key] = {"provider": provider, "state": "INTENT", "provider_task_id": None}
            return SubmissionRecord(idempotency_key, provider, "INTENT", None, False)
        if row["provider"] != provider:
            raise RuntimeError("idempotency key already used by another provider")
        return SubmissionRecord(idempotency_key, row["provider"], row["state"], row["provider_task_id"], True)

    def record_task(self, idempotency_key: str, provider_task_id: str) -> None:
        row = self._rows[idempotency_key]
        if row["provider_task_id"] not in (None, provider_task_id):
            raise RuntimeError("submission already bound to a different provider task")
        row.update(state="SUBMITTED", provider_task_id=provider_task_id)

    def clear(self, idempotency_key: str) -> None:
        with self._lock:
            row = self._rows.get(idempotency_key)
            if row is not None and row["provider_task_id"] is None:
                del self._rows[idempotency_key]


class PostgresSubmissionJournal:
    """Durable journal (migration 026)."""

    durable = True

    def __init__(self, pool) -> None:
        self._pool = pool

    def find(self, key):
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT idempotency_key, provider, state, provider_task_id FROM media_provider_submissions WHERE idempotency_key=%s', (key,))
                row = cur.fetchone()
        return None if row is None else SubmissionRecord(*row, True)

    def keys_with_prefix(self, prefix: str) -> set:
        with self._pool.connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT idempotency_key FROM media_provider_submissions WHERE idempotency_key LIKE %s ESCAPE '\\'", (_like_prefix(prefix),))
                return {r[0] for r in cur.fetchall()}

    def begin_capped(self, idempotency_key: str, *, provider: str, prefix: str, cap: int) -> SubmissionRecord:
        """begin(), refused with SubmissionCapReached when `cap` other keys of `prefix` are already written. ONE transaction holds
        an advisory lock on the prefix while it counts and inserts, so two workers of one build (a re-queued attempt, a zombie)
        cannot both take the last slot."""
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (prefix,))
                    cur.execute("SELECT 1 FROM media_provider_submissions WHERE idempotency_key=%s", (idempotency_key,))
                    if cur.fetchone() is None:
                        cur.execute("SELECT count(*) FROM media_provider_submissions WHERE idempotency_key LIKE %s ESCAPE '\\'", (_like_prefix(prefix),))
                        if cur.fetchone()[0] >= cap:
                            raise SubmissionCapReached(f'{cap} submissions of {prefix!r} are already in the journal')
                    row, preexisting = self._insert(cur, idempotency_key, provider)
        return self._record(row, provider, preexisting)

    def begin_admitted(self, prefix: str, admit, *, provider: str) -> SubmissionRecord:
        """begin() of the key that `admit` returns for the keys already written under `prefix`; an exception of `admit` writes nothing.
        ONE transaction holds an advisory lock on the prefix while it reads and inserts (as begin_capped)."""
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (prefix,))
                    cur.execute("SELECT idempotency_key FROM media_provider_submissions WHERE idempotency_key LIKE %s ESCAPE '\\'", (_like_prefix(prefix),))
                    row, preexisting = self._insert(cur, admit({r[0] for r in cur.fetchall()}), provider)
        return self._record(row, provider, preexisting)

    def begin(self, idempotency_key: str, *, provider: str) -> SubmissionRecord:
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    row, preexisting = self._insert(cur, idempotency_key, provider)
        return self._record(row, provider, preexisting)

    @staticmethod
    def _insert(cur, idempotency_key: str, provider: str):
        cur.execute(
            "INSERT INTO media_provider_submissions(idempotency_key, provider, state) "
            "VALUES(%s,%s,'INTENT') ON CONFLICT (idempotency_key) DO NOTHING "
            "RETURNING idempotency_key, provider, state, provider_task_id",
            (idempotency_key, provider),
        )
        row = cur.fetchone()
        preexisting = False
        if row is None:
            preexisting = True
            cur.execute(
                "SELECT idempotency_key, provider, state, provider_task_id "
                "FROM media_provider_submissions WHERE idempotency_key=%s FOR UPDATE",
                (idempotency_key,),
            )
            row = cur.fetchone()
        return row, preexisting

    @staticmethod
    def _record(row, provider: str, preexisting: bool) -> SubmissionRecord:
        if row is None:
            raise RuntimeError("submission journal row vanished")
        if row[1] != provider:
            raise RuntimeError("idempotency key already used by another provider")
        return SubmissionRecord(row[0], row[1], row[2], row[3], preexisting)

    def record_task(self, idempotency_key: str, provider_task_id: str) -> None:
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE media_provider_submissions SET state='SUBMITTED', provider_task_id=%s, updated_at=now() "
                        "WHERE idempotency_key=%s AND (provider_task_id IS NULL OR provider_task_id=%s)",
                        (provider_task_id, idempotency_key, provider_task_id),
                    )
                    if getattr(cur, "rowcount", 1) != 1:
                        raise RuntimeError("submission already bound to a different provider task")

    def clear(self, idempotency_key: str) -> None:
        with self._pool.connection() as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "DELETE FROM media_provider_submissions "
                        "WHERE idempotency_key=%s AND state='INTENT' AND provider_task_id IS NULL",
                        (idempotency_key,),
                    )


class ContinuedJournal:
    """The journal of a build that continues ANOTHER build (build_checkpoint.picture_build): its pictures are asked under the first build's keys, so
    a picture that build paid for is read from storage and never sent. A row of the first build with no picture behind it (its request ended
    with an unknown outcome and may have been charged) would refuse that key for ever, and with it every build that continues it. The owner's
    coordinator, 2026-12-23: within one build such a request is never sent again; the build the customer chose to continue with sends it
    ONCE more and says so in its evidence (asked_again). So a new request of this build has a row of its own, `<key>|build=<this build>`. The caps
    are the whole chain's and count requests, not pictures: a game's read the rows (CappedJournal, BuildBudgetJournal), a site's read them
    through `askers` (site_art.earlier_requests), and a request sent once more is counted and priced like any new one. Only keys under
    `prefixes` are changed."""

    MARK = '|build='

    def __init__(self, inner, *, build_id: str, prefixes) -> None:
        if not build_id or not prefixes or not all(prefixes):
            raise ValueError('a continued journal needs a build id and the prefixes of its pictures')
        self.inner, self.suffix, self.prefixes = inner, self.MARK + build_id, tuple(prefixes)
        self.asker = build_id
        self.durable = getattr(inner, 'durable', False)

    def _own(self, key: str) -> str:
        """A row that carries its price (a clip or a piece of music, BuildBudgetJournal) is never marked: the price is read from the end of its key, and
        what was paid for is collected under the one key it has, never sent once more."""
        return key + self.suffix if key.startswith(self.prefixes) and self.MARK not in key and BuildBudgetJournal.MARK not in key else key

    def _seen(self, keys) -> set:
        """The rows as a cap reads them, as many as there are: a key counts as begun only when THIS build began it, so a request that is
        sent once more passes the cap like any new one."""
        keys = set(keys)
        begun = {k[:-len(self.suffix)] for k in keys if k.endswith(self.suffix)}
        rest = {k for k in keys if not k.endswith(self.suffix)}
        return begun | {k + '|before' if self._own(k) != k else k for k in rest}

    def begin(self, idempotency_key: str, *, provider: str) -> SubmissionRecord:
        return self.inner.begin(self._own(idempotency_key), provider=provider)

    def begin_capped(self, idempotency_key: str, *, provider: str, prefix: str, cap: int) -> SubmissionRecord:
        return self.inner.begin_capped(self._own(idempotency_key), provider=provider, prefix=prefix, cap=cap)

    def begin_admitted(self, prefix: str, admit, *, provider: str) -> SubmissionRecord:
        return self.inner.begin_admitted(prefix, lambda keys: self._own(admit(self._seen(keys))), provider=provider)

    def keys_with_prefix(self, prefix: str) -> set:
        return self.inner.keys_with_prefix(prefix)

    def find(self, key):
        return self.inner.find(self._own(key)) or self.inner.find(key)       # asked by this build, or by one it continues: both count as spent

    def askers(self, key: str) -> list[str]:
        """The builds that have a request for this key in the journal: '' for the build that owns the pictures, else the build that continued it."""
        return sorted(k[len(key):].removeprefix(self.MARK) for k in self.inner.keys_with_prefix(key) if k == key or k.startswith(key + self.MARK))

    def record_task(self, idempotency_key: str, provider_task_id: str) -> None:
        self.inner.record_task(self._own(idempotency_key), provider_task_id)

    def clear(self, idempotency_key: str) -> None:
        self.inner.clear(self._own(idempotency_key))


def continued_journal(inner, *, build_id: str, picture_build_id: str, prefixes):
    """`inner` as it is for a build that continues no other."""
    return inner if picture_build_id == build_id else ContinuedJournal(inner, build_id=build_id, prefixes=prefixes)


def asked_again(journal, *, build_id: str, picture_build_id: str) -> list[str]:
    """The pictures this build asked once more although a build before it had asked for them and never had them. Read from the durable rows."""
    suffix = ContinuedJournal.MARK + build_id
    keys = journal.keys_with_prefix(f'{picture_build_id}:')
    return sorted(k[:-len(suffix)] for k in keys if k.endswith(suffix) and any(o != k and o.split(ContinuedJournal.MARK)[0] == k[:-len(suffix)] for o in keys))


class CappedJournal:
    """A journal whose begin() for a key under `prefix` is capped at `cap` keys of that prefix (begin_capped of the inner journal):
    the owner's pictures of one game build (game_studio_art.MAX_IMAGES, 40 since 2026-12-21), counted in the durable journal across attempts and workers. Every other key, and
    every other call, goes to the inner journal unchanged."""

    def __init__(self, inner, *, prefix: str, cap: int) -> None:
        if cap < 1 or not prefix:
            raise ValueError('a capped journal needs a prefix and a cap of at least 1')
        self.inner, self.prefix, self.cap = inner, prefix, int(cap)
        self.durable = getattr(inner, 'durable', False)

    def begin(self, idempotency_key: str, *, provider: str) -> SubmissionRecord:
        if idempotency_key.startswith(self.prefix):
            return self.inner.begin_capped(idempotency_key, provider=provider, prefix=self.prefix, cap=self.cap)
        return self.inner.begin(idempotency_key, provider=provider)

    def keys_with_prefix(self, prefix: str) -> set:
        return self.inner.keys_with_prefix(prefix)

    def find(self, key):
        return self.inner.find(key)

    def record_task(self, idempotency_key: str, provider_task_id: str) -> None:
        self.inner.record_task(idempotency_key, provider_task_id)

    def clear(self, idempotency_key: str) -> None:
        self.inner.clear(idempotency_key)


class BuildBudgetJournal:
    """ONE money cap for everything one game build buys from Google, pictures, video and music together (the owner 2026-12-22: 20 USD a game,
    omni_prod/game_video.py). Counted from the durable journal in the same step that writes the row, so a re-queued attempt and a second
    worker see the same sum. No migration: a video's row carries its quoted amount in its own key (`<key>|usd=<amount>`), and a picture's
    row, whose amount the journal is not given, counts as `picture_usd`, the most a picture of this build may be quoted at.
    `pictures_before` are pictures of this game paid for outside its keys (the hero approved in the preview). The cap on the NUMBER of
    pictures (`picture_cap`) is the one CappedJournal keeps. A row that was cleared (Google refused, nothing charged) does not count."""

    MARK = '|usd='

    def __init__(self, inner, *, build_prefix: str, picture_prefix: str, picture_cap: int, picture_usd, video_prefix: str, cap_usd,
                 pictures_before: int = 0, music_prefix: str | None = None) -> None:
        if not build_prefix or not all(p.startswith(build_prefix) and p != build_prefix for p in (picture_prefix, video_prefix)):
            raise ValueError('the picture and video prefixes must lie under the prefix of the build')
        self.inner, self.prefix, self.picture_prefix, self.video_prefix = inner, build_prefix, picture_prefix, video_prefix
        self.cap, self.picture_usd, self.cap_usd = int(picture_cap), Decimal(picture_usd), Decimal(cap_usd)
        self.pictures_before = int(pictures_before)
        if music_prefix is not None and not (music_prefix.startswith(build_prefix) and music_prefix != build_prefix):
            raise ValueError('the music prefix must lie under the prefix of the build')
        self.priced = (video_prefix,) if music_prefix is None else (video_prefix, music_prefix)       # rows that carry their own price
        if self.cap < 1 or self.pictures_before < 0 or not (self.picture_usd.is_finite() and self.picture_usd > 0 and self.cap_usd.is_finite() and self.cap_usd > 0):
            raise ValueError('a build budget needs a positive picture price, picture cap and money cap')
        self.durable = getattr(inner, 'durable', False)
        self.video_limits = None          # (clips, USD) of the video rows alone, on top of the build's cap (a trial provider)

    def limit_video(self, clips: int, usd) -> None:
        usd = Decimal(usd)
        if type(clips) is not int or clips < 1 or not usd.is_finite() or usd <= 0:
            raise ValueError('a video limit needs a positive number of clips and of dollars')
        self.video_limits = (clips, usd)

    def video_left(self) -> tuple:
        """(clips, USD) the video limit (limit_video) still allows, counted from the journal."""
        clips, most = self.video_limits
        mine = [k for k in self.inner.keys_with_prefix(self.prefix) if k.startswith(self.video_prefix)]
        return clips - len(mine), most - sum((Decimal(k.rpartition(self.MARK)[2]) for k in mine), Decimal('0'))

    def _video_room(self, keys, usd: Decimal) -> None:
        clips, most = self.video_limits
        mine = [k for k in keys if k.startswith(self.video_prefix)]
        used = sum((Decimal(k.rpartition(self.MARK)[2]) for k in mine), Decimal('0'))
        if len(mine) >= clips:
            raise SubmissionCapReached(f'{clips} video clips of this build are already in the journal (the trial limit): nothing was sent')
        if used + usd > most:
            raise SubmissionCapReached(f'a video at {usd} USD would pass the {most} USD video limit of the trial ({used} USD used): nothing was sent')

    def _sum(self, keys) -> Decimal:
        pictures = sum(1 for k in keys if k.startswith(self.picture_prefix)) + self.pictures_before
        return self.picture_usd * pictures + sum((Decimal(k.rpartition(self.MARK)[2]) for k in keys if k.startswith(self.priced)), Decimal('0'))

    def spent_usd(self) -> Decimal:
        return self._sum(self.inner.keys_with_prefix(self.prefix))

    def _room(self, keys, usd: Decimal, what: str) -> None:
        spent = self._sum(keys)
        if spent + usd > self.cap_usd:
            raise SubmissionCapReached(f'{what} at {usd} USD would pass the {self.cap_usd} USD cap of this build ({spent} USD used): nothing was sent')

    def begin(self, idempotency_key: str, *, provider: str) -> SubmissionRecord:
        if idempotency_key.startswith(self.priced):
            raise ValueError('a video or a piece of music is begun with its price (begin_priced)')
        if not idempotency_key.startswith(self.picture_prefix):
            return self.inner.begin(idempotency_key, provider=provider)

        def admit(keys):
            if idempotency_key not in keys:
                if sum(1 for k in keys if k.startswith(self.picture_prefix)) >= self.cap:
                    raise SubmissionCapReached(f'{self.cap} pictures of this build are already in the journal')
                self._room(keys, self.picture_usd, 'a picture')
            return idempotency_key
        return self.inner.begin_admitted(self.prefix, admit, provider=provider)

    def begin_priced(self, idempotency_key: str, *, provider: str, usd) -> SubmissionRecord:
        usd = Decimal(usd)
        if not idempotency_key.startswith(self.priced) or self.MARK in idempotency_key:
            raise ValueError(f'a priced key of this build starts with one of {self.priced!r} and does not hold {self.MARK!r}')
        if not usd.is_finite() or usd <= 0:
            raise ValueError('a video or a piece of music is begun only with a positive price')

        def admit(keys):
            written = [k for k in keys if k.startswith(idempotency_key + self.MARK)]
            if written:
                return written[0]           # the row it already has, at the price it was begun with: never a second one
            if self.video_limits and idempotency_key.startswith(self.video_prefix):
                self._video_room(keys, usd)
            self._room(keys, usd, 'a video' if idempotency_key.startswith(self.video_prefix) else 'a piece of music')
            return f'{idempotency_key}{self.MARK}{usd}'
        return self.inner.begin_admitted(self.prefix, admit, provider=provider)

    def _key(self, key: str) -> str:
        if not key.startswith(self.priced):
            return key
        return next(iter(self.inner.keys_with_prefix(key + self.MARK)), key)

    def priced_at(self, key: str) -> Decimal | None:
        """What a video key was begun at, or None when it has no row."""
        found = self._key(key)
        return Decimal(found.rpartition(self.MARK)[2]) if self.MARK in found else None

    def keys_with_prefix(self, prefix: str) -> set:
        return self.inner.keys_with_prefix(prefix)

    def find(self, key):
        return self.inner.find(self._key(key))

    def record_task(self, idempotency_key: str, provider_task_id: str) -> None:
        self.inner.record_task(self._key(idempotency_key), provider_task_id)

    def clear(self, idempotency_key: str) -> None:
        self.inner.clear(self._key(idempotency_key))


# --------------------------------------------------------------------------
# Image sniffing
# --------------------------------------------------------------------------

def sniff_image(data: bytes) -> tuple[str, int | None, int | None]:
    """Return (mime, width, height) from magic bytes, or raise ValueError."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        if len(data) >= 24 and data[12:16] == b"IHDR":
            width, height = struct.unpack(">II", data[16:24])
            return "image/png", width, height
        return "image/png", None, None
    if data.startswith(b"\xff\xd8\xff"):
        i = 2
        while i + 9 < len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xC0, 0xC1, 0xC2):
                height, width = struct.unpack(">HH", data[i + 5:i + 9])
                return "image/jpeg", width, height
            length = struct.unpack(">H", data[i + 2:i + 4])[0]
            i += 2 + length
        return "image/jpeg", None, None
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        width, height = _webp_size(data)
        return "image/webp", width, height
    raise ValueError("provider output is not a PNG, JPEG or WebP image")


def _webp_size(data: bytes) -> tuple[int | None, int | None]:
    """(width, height) of a WebP from its first chunk, or (None, None) when the header is cut short, the first chunk is none of the
    three below, or its signature is wrong (a VP8 start code other than 9d 01 2a, a VP8L byte other than 0x2f). Before 2026-12-20 a WebP
    had no size here, so game_kit.art.check_image never applied its size bounds to one (an 8x8 WebP passed).
      VP8   lossy: frame tag (3 bytes), start code 9d 01 2a, then 14-bit width and height (little-endian, 2 scale bits each)
      VP8L  lossless: signature 0x2f, then 14 bits of width - 1 and 14 bits of height - 1 (little-endian)
      VP8X  extended: 4 bytes of flags, then 24 bits of canvas width - 1 and 24 bits of canvas height - 1 (little-endian)"""
    chunk, body = data[12:16], data[20:]
    if chunk == b"VP8 " and len(body) >= 10 and body[3:6] == b"\x9d\x01\x2a":
        width, height = struct.unpack("<HH", body[6:10])
        return width & 0x3FFF, height & 0x3FFF
    if chunk == b"VP8L" and len(body) >= 5 and body[0] == 0x2F:
        bits = struct.unpack("<I", body[1:5])[0]
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b"VP8X" and len(body) >= 10:
        return int.from_bytes(body[4:7], "little") + 1, int.from_bytes(body[7:10], "little") + 1
    return None, None


# --------------------------------------------------------------------------
# Provider
# --------------------------------------------------------------------------

class PredictionImageProvider:
    paid_external = True

    def __init__(self, *, config: ImageProviderConfig, resolve_reference: Callable[[str], str], journal,
                 urlopen=None, sleep: Callable[[float], None] | None = None, poll_interval_seconds: float = 2.0,
                 spend_env: Mapping[str, str] | None = None,
                 max_rate_limit_wait_seconds: float = 30.0, fetcher: SafeFetcher | None = None,
                 rate_limit_attempts: int = RATE_LIMIT_ATTEMPTS,
                 rate_limit_budget_seconds: float = RATE_LIMIT_BUDGET_SECONDS,
                 rate_limit_backoff_seconds: float = RATE_LIMIT_BACKOFF_SECONDS) -> None:
        if int(rate_limit_attempts) < 1:
            raise ValueError(f"rate_limit_attempts must be at least 1, not {rate_limit_attempts!r}")
        if float(rate_limit_budget_seconds) < 0 or float(rate_limit_backoff_seconds) <= 0:
            raise ValueError("rate_limit_budget_seconds must be >= 0 and rate_limit_backoff_seconds > 0")
        status, reason = config.status()
        if status != "PARTIAL":
            raise ValueError(f"image provider is {status}: {reason}")
        self.config = config
        self.name = config.name
        self.resolve_reference = resolve_reference
        self.journal = journal
        self.urlopen = urlopen or request.urlopen
        # C32 (#93): the kill switches are read here, at the last boundary before a paid request, from the env the
        # provider was built with (build_image_provider passes it; a direct construction reads the process env).
        self.spend_env = os.environ if spend_env is None else spend_env
        # Provider-returned output URLs are untrusted: SSRF-guarded fetch with an
        # optional host allowlist (configured output hosts + the API host).
        api_host = (parse.urlsplit(config.base_url).hostname or "").lower()
        allow = tuple(config.output_hosts) + ((api_host,) if config.output_hosts and api_host else ())
        self.fetcher = fetcher or SafeFetcher(allowed_hosts=allow, max_bytes=config.max_bytes,
                                              timeout_seconds=config.timeout_seconds)
        self.sleep = sleep or time.sleep
        self.poll_interval_seconds = poll_interval_seconds
        self.max_rate_limit_wait_seconds = max_rate_limit_wait_seconds
        self.rate_limit_attempts = int(rate_limit_attempts)
        self.rate_limit_budget_seconds = float(rate_limit_budget_seconds)
        self.rate_limit_backoff_seconds = float(rate_limit_backoff_seconds)
        # Fail-closed journal + provider-side retrieval by task id.
        self.durable_idempotency = True
        self.durable_result_retrieval = True
        self._predictions: dict[str, dict] = {}
        self._submitted_prompts: dict[str, str] = {}

    # -- protocol -----------------------------------------------------------
    def capabilities(self) -> tuple[ProviderCapability, ...]:
        formats = (_FORMATS[self.config.output_format],) + tuple(
            m for m in ("image/png", "image/jpeg", "image/webp") if m != _FORMATS[self.config.output_format])
        return (ProviderCapability(CAPABILITY_KEY, formats, self.config.commercial_use),)

    def health(self) -> str:
        return "HEALTHY"

    def quote(self, requirement: CapabilityRequirement) -> ProviderQuote:
        if requirement.key != CAPABILITY_KEY:
            raise LookupError(f"capability {requirement.key} is not supported by {self.name}")
        units = Decimal(requirement.quantity)
        if not self.config.price_known:     # the owner 2026-11-26: runs; the cost is unknown (no number, not 0)
            from ..provider_contracts import UNPRICED_PREFIX
            return ProviderQuote(
                provider=self.name, capability_key=requirement.key, estimated_cost_usd=Decimal("0"),
                maximum_cost_usd=Decimal("0"), pricing_version=f"{UNPRICED_PREFIX}operator-config:no-price",
                unit_name="image", units=units,
            )
        maximum = self.config.maximum_usd_per_image
        estimated = self.config.estimated_usd_per_image if self.config.estimated_usd_per_image is not None else maximum
        return ProviderQuote(
            provider=self.name, capability_key=requirement.key,
            estimated_cost_usd=estimated * units, maximum_cost_usd=maximum * units,
            pricing_version=f"operator-config:{self.config.price_source}", unit_name="image", units=units,
        )

    def _prompt(self, requirement: CapabilityRequirement) -> str:
        explicit = str(requirement.constraints.get("prompt") or "").strip()
        if explicit:
            return explicit
        # #324 (Michael 2026-11-13): the image is made from the brief -- the clause of the approved request
        # that also becomes its alt (constraints["subject"], set by the capability planner).
        subject = str(requirement.constraints.get("subject") or "").strip()
        if subject:   # the worker normally replaces this with the saved English prompt (image_prompt.py)
            from ..image_prompt import NEGATIVE
            return f"{subject}. Original {requirement.purpose} for a web page; realistic, high quality. {NEGATIVE}"
        return (f"Original {requirement.purpose} for a modern web product. Clean, simple, distinctive; "
                "no text, no third-party logos, trademarks or characters.")

    def _headers(self, *, idempotency_key: str | None = None) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self.resolve_reference(self.config.api_key_ref)}",
                   "Content-Type": "application/json"}
        if self.config.base_url.rstrip("/") == "https://api.replicate.com/v1":
            headers["User-Agent"] = "148AI/1.0"
            headers["Accept"] = "application/json"
        if idempotency_key and self.config.idempotency_header:
            headers[self.config.idempotency_header] = idempotency_key
        return headers

    def _refuse_when_spend_is_off(self) -> None:
        from ..model_policy import SPEND_DISABLED, ModelPolicyViolation, external_spend_enabled
        if not external_spend_enabled(self.spend_env):
            raise ModelPolicyViolation(SPEND_DISABLED)

    def _json(self, method: str, url: str, *, body: dict | None = None, idempotency_key: str | None = None,
              stops_spend: bool = False) -> dict:
        if method != "GET" and not stops_spend:  # C32: default-deny; only a cancel may be sent with the switches closed
            self._refuse_when_spend_is_off()
        req = request.Request(url, method=method, headers=self._headers(idempotency_key=idempotency_key),
                              data=None if body is None else json.dumps(body).encode())
        with self.urlopen(req, timeout=self.config.timeout_seconds) as resp:
            return json.loads(resp.read().decode() or "{}")

    def submit(self, requirement: CapabilityRequirement, *, idempotency_key: str) -> ProviderTaskHandle:
        if requirement.key != CAPABILITY_KEY:
            raise LookupError(f"capability {requirement.key} is not supported by {self.name}")
        self._refuse_when_spend_is_off()         # C32 (#93): before any journal intent and before any request
        record = self.journal.begin(idempotency_key, provider=self.name)
        if record.provider_task_id:
            return ProviderTaskHandle(self.name, record.provider_task_id, requirement.id, idempotency_key)
        if record.preexisting and not self.config.idempotency_header:
            raise AmbiguousSubmission(
                f"{self.name}: a previous submit for {idempotency_key} may have reached the provider and the "
                "provider has no declared idempotency header; manual reconciliation required")
        body: dict[str, Any] = {"input": {"prompt": self._prompt(requirement),
                                          "output_format": self.config.output_format}}
        if self.config.model in _SINGLE_OUTPUT_MODELS:   # exact: a longer id (-ultra, -dev) is another model
            # FLUX 1.1 [pro] makes one image per prediction and takes no num_outputs: a quantity above 1 would be
            # paid for once and delivered once, so it is refused here, before any request.
            if int(requirement.quantity) != 1:
                self.journal.clear(idempotency_key)
                raise ValueError(f"{self.config.model} makes one image per request; quantity {requirement.quantity}")
        else:
            body["input"]["num_outputs"] = int(requirement.quantity)
        ratio = str(requirement.constraints.get("aspect_ratio") or "")
        if ratio and self.config.base_url.rstrip("/") == "https://api.replicate.com/v1":
            body["input"]["aspect_ratio"] = ratio      # #324: the proportions its page purpose needs
        # Owner 2026-11-30 (logo sketches): model inputs beyond the prompt -- a smaller render (megapixels) -- from a
        # closed list. A key outside it raises: an input nobody reviewed never reaches a paid request.
        extra = requirement.constraints.get("input_extra") or {}
        unknown = sorted(set(extra) - set(EXTRA_INPUTS))
        if unknown:
            raise ValueError(f"input_extra keys {unknown} are not allowed; allowed: {sorted(EXTRA_INPUTS)}")
        if self.config.base_url.rstrip("/") == "https://api.replicate.com/v1":
            body["input"].update({k: extra[k] for k in extra})
        if self.config.version:
            body["version"] = self.config.version
        else:
            # Replicate official model identity lives in the request path.
            # Other prediction APIs retain their existing model field.
            if not (self.config.base_url == "https://api.replicate.com/v1"
                    and self.config.submit_path.startswith("/models/")):
                body["model"] = self.config.model
        attempt, waited = 0, 0.0
        while True:
            attempt += 1
            try:
                prediction = self._json("POST", self.config.base_url + self.config.submit_path, body=body,
                                        idempotency_key=idempotency_key)
                break
            except error.HTTPError as exc:
                if exc.code == 429:
                    # a 429 proves nothing was created, so the same request (same idempotency key) is safe to repeat
                    retry_after = parse_retry_after_seconds(exc.headers.get("Retry-After"))
                    wait = (max(float(retry_after), 1.0) if retry_after is not None
                            else self.rate_limit_backoff_seconds * 2 ** (attempt - 1))
                    if attempt >= self.rate_limit_attempts or waited + wait > self.rate_limit_budget_seconds:
                        _LOG.error("IMAGE_PROVIDER_RATE_LIMITED_GIVING_UP provider=%s attempt=%s/%s waited=%.1fs "
                                   "retry_after=%s", self.name, attempt, self.rate_limit_attempts, waited, retry_after)
                        self.journal.clear(idempotency_key)  # rejected before creation: safe to retry later
                        raise ProviderRateLimited(f"{self.name} rate limited submit",
                                                  retry_after_seconds=retry_after) from None
                    _LOG.warning("IMAGE_PROVIDER_RATE_LIMITED provider=%s attempt=%s/%s retry_after=%s waiting=%.1fs",
                                 self.name, attempt, self.rate_limit_attempts, retry_after, wait)
                    self.sleep(wait)
                    waited += wait
                    continue
                if 400 <= exc.code < 500:
                    self.journal.clear(idempotency_key)  # definite rejection: nothing was created
                    raise RuntimeError(f"{self.name} rejected submit: HTTP {exc.code}") from None
                raise RuntimeError(f"{self.name} submit outcome unknown: HTTP {exc.code}") from None  # keep INTENT
        task_id = str(prediction.get("id") or "").strip()
        if not task_id:
            raise RuntimeError(f"{self.name} submit returned no task id")
        self.journal.record_task(idempotency_key, task_id)
        self._predictions[task_id] = prediction
        self._submitted_prompts[task_id] = body["input"]["prompt"]
        return ProviderTaskHandle(self.name, task_id, requirement.id, idempotency_key)

    def _task_url(self, task_id: str) -> str:
        return f"{self.config.base_url}/predictions/{parse.quote(task_id, safe='')}"

    def poll(self, handle: ProviderTaskHandle) -> ProviderTaskState:
        self.sleep(self.poll_interval_seconds)
        try:
            prediction = self._json("GET", self._task_url(handle.provider_task_id))
        except error.HTTPError as exc:
            if exc.code == 429:
                wait = parse_retry_after_seconds(exc.headers.get("Retry-After")) or self.poll_interval_seconds
                self.sleep(min(float(wait), self.max_rate_limit_wait_seconds))
                return ProviderTaskState("RUNNING", None)
            raise
        self._predictions[handle.provider_task_id] = prediction
        status = str(prediction.get("status") or "").lower()
        if status == "succeeded":
            return ProviderTaskState("SUCCEEDED", 1.0)
        if status == "failed":
            return ProviderTaskState("FAILED", None, "provider_failed", str(prediction.get("error") or "")[:500])
        if status in {"canceled", "cancelled"}:
            return ProviderTaskState("CANCELLED", None)
        if status in {"starting", "queued"}:
            return ProviderTaskState("QUEUED", 0.0)
        return ProviderTaskState("RUNNING", None)

    def _download(self, url: str) -> bytes:
        parsed = parse.urlsplit(url)
        headers = {}
        if parsed.netloc == parse.urlsplit(self.config.base_url).netloc:
            headers = {"Authorization": self._headers()["Authorization"]}  # never sent to other hosts
        try:
            data, _ = self.fetcher.get(url, headers=headers)
        except UnsafeURL as exc:
            err = ValueError(f"provider output URL rejected: {exc}")
            err.url_host, err.url_hop = exc.host, exc.hop   # #324: bare host + which hop, for the status log only
            raise err from None
        return data

    def collect(self, handle: ProviderTaskHandle) -> ProviderExecutionResult:
        prediction = self._predictions.get(handle.provider_task_id)
        if not prediction or str(prediction.get("status")).lower() != "succeeded":
            prediction = self._json("GET", self._task_url(handle.provider_task_id))
        if str(prediction.get("status")).lower() != "succeeded":
            raise RuntimeError(f"{self.name} task {handle.provider_task_id} is not succeeded")
        output = prediction.get("output")
        urls = [output] if isinstance(output, str) else [u for u in (output or []) if isinstance(u, str)]
        if not urls:
            raise RuntimeError(f"{self.name} task {handle.provider_task_id} returned no output")
        payloads = []
        for index, url in enumerate(urls):
            data = self._download(url)
            mime, width, height = sniff_image(data)
            digest = hashlib.sha256(data).hexdigest()
            # The provider's echoed input wins; otherwise the prompt this process
            # submitted. After a crash with no echo the hash is honestly unknown.
            prompt = (str((prediction.get("input") or {}).get("prompt") or "")
                      or self._submitted_prompts.get(handle.provider_task_id, ""))
            payloads.append(ProviderArtifactPayload(
                mime_type=mime, data=data,
                filename=f"{handle.capability_requirement_id}-{index + 1}.{_EXT[mime]}",
                metadata={"width": width, "height": height, "commercial_use": self.config.commercial_use,
                          "license": self.config.license or "not declared", "output_format": _EXT[mime]},
                provenance={
                    "provider": self.name, "model": prediction.get("model") or self.config.model,
                    "version": prediction.get("version") or self.config.version or None,
                    "provider_task_id": handle.provider_task_id, "idempotency_key": handle.idempotency_key,
                    "created_at": prediction.get("created_at"), "completed_at": prediction.get("completed_at"),
                    "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest() if prompt else None,
                    "sha256": digest, "output_host": parse.urlsplit(url).netloc,
                },
            ))
        metrics = prediction.get("metrics") or {}
        return ProviderExecutionResult(
            artifacts=(), actual_cost_usd=_cost(prediction.get("cost_usd")),
            usage={"predict_time_seconds": metrics.get("predict_time"), "outputs": len(payloads),
                   "provider_status": prediction.get("status"),
                   **computed_from_usage(self.config, outputs=len(payloads), status=prediction.get("status"))},
            evidence={"adapter": "PredictionImageProvider", "provider_task_id": handle.provider_task_id,
                      "commercial_use": self.config.commercial_use},
            payloads=tuple(payloads),
        )

    def cancel(self, handle: ProviderTaskHandle) -> None:
        self._json("POST", self._task_url(handle.provider_task_id) + "/cancel", stops_spend=True)
        self._predictions.pop(handle.provider_task_id, None)


# --------------------------------------------------------------------------
# Readiness + build-stage wiring
# --------------------------------------------------------------------------

def image_provider_readiness(env: Mapping[str, str] | None = None) -> dict[str, Any]:
    values = os.environ if env is None else env
    if _clean(values, 'OMNI_GOOGLE_IMAGE_MODEL'):
        from .google_image import readiness
        return {'capability_key': CAPABILITY_KEY, 'provider': 'google', **readiness(values),
                'truth_note': 'LIVE requires a generated and verified artifact.'}
    config = ImageProviderConfig.from_env(values)
    status, reason = config.status()
    return {
        "capability_key": CAPABILITY_KEY,
        "provider": config.name if config.base_url else None,
        "status": status,
        "reason": reason,
        "commercial_use": config.commercial_use,
        "optional_media": {key: "NOT_CONFIGURED" for key in OPTIONAL_MEDIA_KEYS},
        "truth_note": "Configuration is at most PARTIAL; LIVE needs a real generated, verified artifact.",
    }


def build_image_provider(env: Mapping[str, str] | None = None, *, journal, urlopen=None, fetcher=None, artifact_store=None):
    env = os.environ if env is None else env
    if _clean(env, 'OMNI_GOOGLE_IMAGE_MODEL'):
        # The owner 2026-12-12: Google is the image provider and Replicate is not used. Once the operator named a Google
        # model, nothing below this branch can run: a Google configuration that cannot work is an error that says why,
        # never None (no image, said nowhere) and never the Replicate path.
        from .google_image import GoogleImageProvider, readiness
        state = readiness(env)
        if state['status'] != 'PARTIAL':
            raise ImageProviderNotConfigured('Google image provider ' + state['status'] + ': ' + state['reason']
                                             + ' (OMNI_GOOGLE_IMAGE_MODEL is set, so Replicate is not used)')
        return GoogleImageProvider(env, journal=journal, artifact_store=artifact_store, urlopen=urlopen)
    config = ImageProviderConfig.from_env(env)
    if config.status()[0] != "PARTIAL":
        return None

    def resolve(reference: str) -> str:
        if reference.startswith("env:"):
            value = _clean(env, reference[4:])
            if not value:
                raise RuntimeError("image provider key not configured")
            return value
        from ..secrets_manager import VaultHttpConfig, VaultHttpSecretResolver
        base = _clean(env, "OMNI_VAULT_ADDR")
        if not base:
            raise RuntimeError("vault reference used but OMNI_VAULT_ADDR is not configured")
        return VaultHttpSecretResolver(VaultHttpConfig(base_url=base)).resolve(reference)

    return PredictionImageProvider(config=config, resolve_reference=resolve, journal=journal, urlopen=urlopen,
                                   fetcher=fetcher, spend_env=env)


def _blocked_resolver(reason: str):
    from ..capability_worker import CapabilityStageBlocked

    def resolve(plan) -> dict:
        wanted = [r.id for r in plan.requirements if r.key == CAPABILITY_KEY]
        if wanted:
            raise CapabilityStageBlocked('image provider NOT_CONFIGURED: ' + reason,
                                         evidence={'image_provider': {'status': 'NOT_CONFIGURED', 'reason': reason,
                                                                      'requirements': wanted}})
        return {}
    return resolve


def build_image_capability_stage(*, env: Mapping[str, str] | None, repository, artifact_store, journal,
                                 worker_id: str, urlopen=None, fetcher=None):
    """DurableCapabilityBuildStage with the configured image provider (or none)."""
    from ..capability_executor import CapabilityExecutor
    from ..capability_worker import DurableCapabilityBuildStage
    from ..provider_registry import ProviderRegistry

    try:
        provider = build_image_provider(env, journal=journal, urlopen=urlopen, fetcher=fetcher, artifact_store=artifact_store)
    except ImageProviderNotConfigured as exc:
        # A build whose plan asks for an image (required or not) is blocked with the reason; a build with no image is not.
        return DurableCapabilityBuildStage(repository=repository, assignments_resolver=_blocked_resolver(str(exc)))
    if provider is None:
        return DurableCapabilityBuildStage(repository=repository, assignments_resolver=lambda plan: {})
    registry = ProviderRegistry([provider])
    executor = None
    if artifact_store is not None:
        executor = CapabilityExecutor(provider_registry=registry, repository=repository,
                                      artifact_store=artifact_store, worker_id=worker_id)
    return DurableCapabilityBuildStage(repository=repository, executor=executor,
                                       assignments_resolver=capability_assignments_resolver(registry))


def build_image_quote_resolver(env: Mapping[str, str] | None = None):
    """Pricing-only resolver for the API process: identical routing to the
    worker stage, no journal writes, no network calls."""
    from ..provider_registry import ProviderRegistry

    try:
        provider = build_image_provider(env, journal=MemorySubmissionJournal())
    except ImageProviderNotConfigured:
        return lambda plan: {}     # pricing only; the reason is in image_provider_readiness() and blocks the build itself
    if provider is None:
        return lambda plan: {}
    return capability_assignments_resolver(ProviderRegistry([provider]))


def capability_assignments_resolver(registry):
    """Shared by pricing (API) and execution (worker) so they can never diverge."""
    from ..capability_executor import CapabilityExecutionAssignment
    from ..provider_router import CapabilityProviderRouter, CapabilityRoutingPolicy, ProviderCandidate

    router = CapabilityProviderRouter()

    def resolve(plan) -> dict:
        assignments = {}
        for requirement in plan.requirements:
            candidates = []
            for candidate_provider in registry.providers_for(requirement.key):
                capability = next(c for c in candidate_provider.capabilities() if c.capability_key == requirement.key)
                candidates.append(ProviderCandidate(
                    provider=candidate_provider.name, quality=50, latency_ms=0,
                    quote=candidate_provider.quote(requirement), health=candidate_provider.health(),
                    output_formats=capability.output_formats, commercial_use=capability.commercial_use))
            if not candidates:
                continue
            try:
                selection = router.select(requirement=requirement, candidates=candidates,
                                          policy=CapabilityRoutingPolicy(require_commercial_use=True))
            except LookupError:
                continue  # e.g. provider not cleared for commercial use: stays NOT_CONFIGURED
            assignments[requirement.id] = CapabilityExecutionAssignment(
                provider=selection.candidate.provider, quote=selection.candidate.quote)
        return assignments

    return resolve
