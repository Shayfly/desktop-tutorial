"""One second try for a generated image that does not show what the customer asked for (the owner, 2026-11-30).

Before: the vision check (image_match, lens 11) stopped the build on the first mismatch of the page's main picture and left
a secondary one out. A generator draws the wrong subject now and then (eggs for beef, mountains for bread); asking again
with the subject said plainly usually fixes it, for the price of one more image (about $0.04 on flux-1.1-pro).

The rule, in one place:
  * Only a picture the CUSTOMER asked for is retried (a required image requirement). The default hero nobody asked for
    stays optional: kept when it matches, dropped when it does not, never paid for twice.
  * One extra paid image per image slot, ever. The retry is the requirement `<slot>-retry` (constraints.retry_of), added
    to the build's own capability requirements by capability_repository.add_retry_requirement, which refuses a retry of
    a retry. It runs through the same CapabilityExecutor as every image: the provider's idempotency key, the attempt
    lease, the artifact verification, and the usage event of the cost ledger (provider_usage_events, written in the
    same transaction that marks the retry VERIFIED) -- so its cost is the ledger's, not an estimate made here.
  * The judge is the existing one (image_match._ask, the build gateway's vision route). The first verdict is kept for
    the unchanged images (a cache by bytes and question), so a picture that matched is not asked about twice.
  * The retry must fit the capability ceiling of the build (what the build was authorised to spend on assets): the
    maximum cost of every usage event so far plus the retry's own maximum. When it does not fit, the retry is not made
    and the evidence says so.
  * A second mismatch is loud, never accepted: the main picture stops the build (image_match.verify raises, and the
    error says it was retried), a secondary one is left out and told to the customer, as before; every case logs
    IMAGE_MISMATCH_AFTER_RETRY at error level and keeps both pictures' verdicts in the build's evidence.
  * Every outcome is a row of the evidence (`image_retry`): REGENERATED (with the retry's cost from the ledger) or
    NOT_RETRIED (with the reason: no executor, over the ceiling, the provider failed, ...). A retry that could not be made
    leaves the first mismatch to be handled exactly as it was before this module.
"""
from __future__ import annotations

import dataclasses
import hashlib
import logging
import os
import time
from decimal import Decimal

from .capabilities import CapabilityPlan, CapabilityRequirement
from .capability_repository import RETRY_SUFFIX

_LOG = logging.getLogger(__name__)
IMAGE_CAPABILITY = 'media.image.generate'

# Said to the generator on the second try: the subject, large and alone. The Hebrew words the vision model saw are never
# sent (the image prompt is English; image_prompt.validate_english).
CLARIFIED = ('Main subject, large and centred in the frame: {english}. The picture must show exactly this subject as its '
             'main subject, and nothing else in its place.{not_this} Original {purpose} for a web page{finish}. {negative}')


def image_retry_enabled(env=None) -> bool:
    """OMNI_IMAGE_RETRY: 'on' (default) or '0'. Any other value fails loudly."""
    mode = (os.environ if env is None else env).get('OMNI_IMAGE_RETRY', 'on').strip().lower()
    if mode not in ('on', '0'):
        raise ValueError(f"OMNI_IMAGE_RETRY must be 'on' or '0', not {mode!r}")
    return mode == 'on'


def clarified_prompt(constraints, purpose: str, shows: str = '') -> str:
    """The retry's English prompt: the saved English description of the subject (constraints.prompt_en), said as the one
    main subject, and -- when the vision model's answer is plain English -- what it must not be."""
    from .image_prompt import NEGATIVE, _NON_LATIN, finish_for
    english = str((constraints or {}).get('prompt_en') or '').strip().rstrip('.')
    if not english:
        raise ValueError('the image has no saved English description to clarify')
    seen = ' '.join((shows or '').split()).strip(' ."\'')[:80]
    not_this = f' It is not: {seen}.' if seen and not _NON_LATIN.search(seen) else ''
    finish = finish_for(english, str((constraints or {}).get('style') or ''))     # a drawn picture is not made "realistic"
    return CLARIFIED.format(english=english, not_this=not_this, purpose=purpose, finish=finish, negative=NEGATIVE)


def _paid_but_malformed(exc) -> bool:
    """True only for a failure that was billed and answered with something that is not JSON (every route rejected its
    answer): asking again would pay again for the same prose. A transport or HTTP error (529, 503, a timeout) is not
    kept: the final check asks again, as it did before the memo kept failures."""
    from .model_gateway import ModelJSONRejected
    if isinstance(exc, ModelJSONRejected):
        return True
    kinds = getattr(exc, 'route_failures', None)
    return bool(kinds) and all(isinstance(k, type) and issubclass(k, ModelJSONRejected) for k in kinds)


class _Memo:
    """Keep vision answers and failures by request and image bytes so the first pass and normal check do not bill twice."""

    def __init__(self, inner):
        self._inner, self._answers, self._errors = inner, {}, {}

    def complete_json(self, **kwargs):
        key = (kwargs.get('task'), kwargs.get('system'), kwargs.get('user'),
               tuple(hashlib.sha256(bytes(b)).hexdigest() for b in kwargs.get('images') or ()))
        if key in self._errors:
            raise self._errors[key]
        if key not in self._answers:
            try:
                self._answers[key] = self._inner.complete_json(**kwargs)
            except Exception as exc:
                if _paid_but_malformed(exc):
                    self._errors[key] = exc
                raise
        answer = self._answers[key]
        return dict(answer) if isinstance(answer, dict) else answer

    def __getattr__(self, name):
        return getattr(self._inner, name)


class ImageRetrier:
    """Makes the one retry of an image slot through the build's own capability stage."""

    def __init__(self, *, stage, plan, build_id: str, project_id: str, authorized_maximum_usd, store, prompt: str,
                 now=time.time):
        for part in ('repository', 'executor', 'assignments_resolver'):
            if getattr(stage, part, None) is None:
                raise ValueError(f'the capability stage has no {part}: an image cannot be retried')
        self.stage, self.plan, self.build_id, self.project_id = stage, plan, build_id, project_id
        self.authorized = Decimal(str(authorized_maximum_usd))
        self.store, self.prompt, self.now = store, prompt, now

    def _requirement(self, rid: str) -> CapabilityRequirement | None:
        return next((r for r in self.plan.requirements if r.id == rid and r.key == IMAGE_CAPABILITY), None)

    def _ledger(self, requirement_id: str) -> dict | None:
        events = [e for e in self.stage.repository.usage_for_build(build_id=self.build_id)
                  if e.get('requirement_id') == requirement_id]
        if not events:
            return None
        e = events[-1]
        keep = ('event_key', 'provider', 'pricing_version', 'estimated_cost_usd', 'maximum_cost_usd', 'actual_cost_usd')
        return {k: (None if e.get(k) is None else str(e[k])) for k in keep}

    def retry(self, image, shows: str = '') -> tuple[object | None, dict]:
        """(the new image in the slot of `image`, the evidence row). No image, and the reason in the row, when the retry
        was not made or did not come out; never raises for those."""
        row = {'requirement_id': image.requirement_id, 'first_sha256': image.sha256, 'first_shows': str(shows)[:200]}

        def refused(why: str) -> tuple[None, dict]:
            _LOG.warning('IMAGE_NOT_RETRIED build=%s requirement=%s: %s', self.build_id, image.requirement_id, why)
            return None, {**row, 'status': 'NOT_RETRIED', 'reason': why}

        original = self._requirement(image.requirement_id)
        if original is None:
            return refused('the picture is not an image requirement of the plan')
        subject = str((original.constraints or {}).get('subject') or '')
        detail = str((original.constraints or {}).get('detail') or '')
        from .capability_planner import is_style_only
        from .image_match import judgeable
        if not judgeable(subject, detail) or is_style_only(subject):
            # a second try from a subject that shows nothing repeats the same prompt: it is paid for and cannot fix it
            # (production 2026-12-17: the subject was a style sentence). Said at error level; the first verdict stands.
            _LOG.error('IMAGE_RETRY_NO_CONCRETE_SUBJECT build=%s requirement=%s subject=%r', self.build_id,
                       image.requirement_id, subject[:120])
            return refused('the picture\'s subject has no concrete content (only style words, or under three letters): '
                           'a retry would repeat the same prompt')
        if original.quantity != 1:
            return refused('the slot makes more than one image: a single retry cannot replace one of them')
        try:
            stored = {r['requirement_id']: r for r in self.stage.repository.requirements(build_id=self.build_id)}
            if original.id + RETRY_SUFFIX in stored:
                # a resumed build: the retry was already made (or begun) with this prompt; it is the retry, not a new one
                constraints = dict(stored[original.id + RETRY_SUFFIX]['constraints'])
            else:
                constraints = dict(original.constraints or {})
                constraints.update(prompt=clarified_prompt(constraints, original.purpose, shows), retry_of=original.id,
                                   retry_attempt=1, first_sha256=image.sha256)
            retry_req = CapabilityRequirement(id=original.id + RETRY_SUFFIX, key=IMAGE_CAPABILITY,
                                              purpose=original.purpose, required=False, quantity=1,
                                              constraints=constraints)
            single = CapabilityPlan(requirements=(retry_req,), target_keys=(), notes=('image-retry',))
            assignments = dict(self.stage.assignments_resolver(single) or {})
            assignment = assignments.get(retry_req.id)
            if assignment is None:
                return refused('no provider is assigned to the retry')
            spent_maximum = sum((Decimal(str(e.get('maximum_cost_usd') or 0))
                                 for e in self.stage.repository.usage_for_build(build_id=self.build_id)
                                 if e.get('requirement_id') != retry_req.id), Decimal('0'))
            cost = Decimal(str(assignment.quote.maximum_cost_usd))
            before = {rid: r['status'] for rid, r in stored.items()}
            if before.get(retry_req.id) != 'VERIFIED' and getattr(self.stage, 'only_delivering', None) is True:     # a retry already made is used
                return refused('a finished build is being delivered: no new picture is paid for')
            if before.get(retry_req.id) != 'VERIFIED' and spent_maximum + cost > self.authorized:
                return refused(f'the retry (at most {cost} USD) does not fit the capability ceiling '
                               f'({spent_maximum} of {self.authorized} USD already authorised)')
            self.stage.repository.add_retry_requirement(build_id=self.build_id, requirement=retry_req)
            summary = self.stage.executor.execute_plan(build_id=self.build_id, project_id=self.project_id, plan=single,
                                                       assignments={retry_req.id: assignment}, now=self.now())
            rows = {r['requirement_id']: r for r in self.stage.repository.requirements(build_id=self.build_id)}
            done = rows[retry_req.id]
            broke = (done.get('verification') or {}).get('failure_reason') if done['status'] == 'FAILED' else None
            if broke:                                # the executor kept the provider's error in the row: said here as loudly as one it raises
                raise RuntimeError(broke)
            if done['status'] != 'VERIFIED':
                return refused(f'the retry did not complete ({summary.status}, requirement {done["status"]})')
            from .generated_images import collect
            evidence = {'requirements': [{'requirement_id': retry_req.id, 'capability_key': IMAGE_CAPABILITY,
                                          'status': 'VERIFIED', 'artifact_key': done.get('artifact_key'),
                                          'verification': dict(done.get('verification') or {})}]}
            fresh = collect(plan=single, evidence=evidence, store=self.store, prompt=self.prompt)
        except Exception as exc:                 # fail closed and loud: the first mismatch is then handled as it was
            _LOG.error('IMAGE_RETRY_FAILED build=%s requirement=%s: %s: %s', self.build_id, image.requirement_id,
                       type(exc).__name__, exc)
            return None, {**row, 'status': 'NOT_RETRIED', 'reason': f'{type(exc).__name__}: {str(exc)[:300]}'}
        if len(fresh) != 1:
            return refused(f'the retry delivered {len(fresh)} images, not one')
        new = dataclasses.replace(fresh[0], index=image.index, requirement_id=image.requirement_id)
        return new, {**row, 'status': 'REGENERATED', 'retry_requirement_id': retry_req.id,
                     'retry_sha256': new.sha256, 'reused': before.get(retry_req.id) == 'VERIFIED',
                     'ledger': self._ledger(retry_req.id)}


def first_pass(vision, images, *, wanted: set, subjects: dict, retrier,
               context: dict | None = None) -> tuple[list, list[dict], object]:
    """Judge every image the customer asked for once; for each mismatch make the one retry and put the new image in its
    slot. Returns (the images, the retry rows, the vision gateway to use for the normal check: it replays these
    answers). A judgement that cannot be made is not a mismatch: the image stays and the normal check fails it loudly."""
    from .image_match import _ask, _context
    memo = _Memo(vision)
    out, rows = [], []
    for img in images:
        subject = (subjects.get(img.requirement_id) or '').strip()
        if img.requirement_id not in wanted or not subject:
            out.append(img)
            continue
        try:
            verdict = _ask(memo, img, subject, _context(context, img.requirement_id))
        except Exception as exc:
            _LOG.warning('IMAGE_FIRST_PASS_NOT_RUN requirement=%s: %s', img.requirement_id, exc)
            out.append(img)
            continue
        if verdict['matches']:
            out.append(img)
            continue
        new, row = retrier.retry(img, shows=str(verdict.get('shows') or ''))
        row.update(first_reason=str(verdict.get('reason') or '')[:300])
        rows.append(row)
        out.append(new if new is not None else img)
    return out, rows, memo


def annotate(verdicts: list[dict], rows: list[dict]) -> None:
    """Say on the final verdict of each retried slot that it came after a retry; a mismatch after one is logged as an
    error. The rows are the evidence of the retry, the verdicts the evidence of the check."""
    retried = {r['requirement_id']: r for r in rows if r.get('status') == 'REGENERATED'}
    for verdict in verdicts:
        row = retried.get(verdict.get('requirement_id'))
        if row is None:
            continue
        verdict['after_retry'] = True
        verdict['first_sha256'] = row['first_sha256']
        verdict['first_shows'] = row['first_shows']
        if verdict.get('status') in ('MISMATCH', 'DROPPED', 'NOT_RUN'):
            row['second_status'] = verdict['status']
            _LOG.error('IMAGE_MISMATCH_AFTER_RETRY requirement=%s asked=%r shows=%r', verdict.get('requirement_id'),
                       verdict.get('subject'), verdict.get('shows'))
        else:
            row['second_status'] = verdict.get('status')
