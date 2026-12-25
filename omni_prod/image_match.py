"""Lens 11, rule I-01 (delivery gate v2.2, signed by Michael 2026-11-14): a generated image shows what the customer
asked to see, or the build stops before any code is generated.

Two incidents: the bakery (bld_5a37dc27, 13.11) asked for sourdough loaves on a wooden shelf and got mountains; the
butcher (bld_83529c13, 14.11) asked for "נתחי בקר טריים על נייר קצבים על דלפק שיש" and got eggs. In both, the prompt
sent to the image model was right (the butcher's: "Fresh cuts of beef on butcher paper atop a marble counter..."),
and the page carried exactly the image the provider returned (sha256 b2b81b8e... = the stored artifact). The
provider check only proved the bytes are a PNG of a sane size. Nothing looked at WHAT is in the picture.

Here a vision-capable model, routed through the build's own gateway (so the budget and the write-ahead ledger
apply), is shown each generated image with the customer's subject and answers whether the picture shows it.

Blocking, and fail-closed: a mismatch blocks; so does a check that could not run (no vision route, an error, an
answer that is not the expected JSON) -- "a required check that cannot run cannot pass", said with the reason. One
call per image, for every image the plan generated: the loop's bound is the plan's own list of images, never a fixed
number (the owner, 2026-12-13: a cap of 50 pictures a build, capability_planner.MAX_IMAGES_PER_BUILD; before 2026-11-26 more than 8 failed the build). What this does NOT
prove: that the model judges correctly. That is the lens's calibration (spec section 8), not a test.
"""
from __future__ import annotations

import json
import logging
import re

from .capability_worker import CapabilityStageBlocked
from .build_control import BuildDeadline
from .intake.budget import BudgetError
from .model_policy import ModelPolicyViolation

_SYSTEM = (
    'You check a generated image against what a customer asked to see. You get ONE image, the customer\'s own '
    'words describing it (often Hebrew), and -- when known -- the business the page is for, the kind of picture '
    '(main image, gallery picture, picture of one dish) and the description of the dish. Decide only whether the main '
    'subject of the image is what the words describe -- not quality, style or taste. A different main subject (mountains '
    'for bread, eggs for beef, fabric for a restaurant) does not match. When the words are only a generic request '
    '("a main image", "a picture"), they say nothing about the subject: the image matches only if it is something this '
    'business would show on its page. Never answer that a generic request matches just because it is generic: an '
    'image unrelated to the business (fabric, a landscape, an object that has nothing to do with it) does NOT match. '
    'Answer ONE JSON object: {"matches": true|false, "shows": "<the main subject you see, a few words, in the '
    'language of the request>", "reason": "<one short sentence>"}.'
)
MIN_SUBJECT_LETTERS = 2      # a subject with fewer letters cannot be judged: the check cannot run, so it does not pass


class ImageDoesNotMatch(CapabilityStageBlocked):
    """A generated image does not show what the customer asked for (or the check could not run)."""
    error_code = 'image_mismatch'


ROLLOUT_NOT_RUN = ('rollout: the image check runs on founder builds until the review route of customer builds is '
                   'verified to accept images (OMNI_IMAGE_MATCH=founder)')


def enabled_for(request: dict | None) -> bool:
    """OMNI_IMAGE_MATCH: 'founder' (default) -- founder builds only, the route proven to see images (the design
    review's screenshots are judged there, e.g. bld_83529c13 by gpt-6.1-sol); 'all' -- every build, once the customer
    route is verified; '0' -- off. Any other value fails loudly (Michael 2026-11-15: before this touches a customer,
    verify the route; otherwise a text-only reviewer would fail good builds)."""
    import os
    mode = os.getenv('OMNI_IMAGE_MATCH', 'founder').strip().lower()
    if mode not in ('founder', 'all', '0'):
        raise ValueError(f"OMNI_IMAGE_MATCH must be 'founder', 'all' or '0', not {mode!r}")
    if mode == 'all':
        return True
    if mode == '0':
        return False
    from .pricing import m5_founder_account
    return bool(m5_founder_account((request or {}).get('user_id')))


def judgeable(subject: str, detail: str = '') -> bool:
    """Can a picture be judged against these words? The subject and the dish's description together hold at least
    MIN_SUBJECT_LETTERS letters ("תה" with "תה צמחים" can; "א" alone cannot)."""
    return len(re.findall(r'[^\W\d_]', f'{subject or ""} {detail or ""}')) >= MIN_SUBJECT_LETTERS


def _ask(gateway, image, subject: str, context: dict | None = None) -> dict:
    """One vision call. `context` (generated_images.judge_context): {'business': the brief's business line, 'kind':
    'hero'|'gallery'|'dish'|'icon', 'detail': the dish's description}; what is known goes in the question, so a generic
    request is judged for relevance to the business (production 2026-12-13, bld_85c75f5d: asked "does it show תמונה
    ראשית", with no business, the judge passed fabric and a canyon). A subject with fewer than MIN_SUBJECT_LETTERS
    letters is no question: it raises, and every caller says NOT_RUN for it (never a pass)."""
    if not judgeable(subject, (context or {}).get('detail') or ''):
        raise ValueError(f'the subject {subject!r} is too short to check a picture against')
    question = {'customer_asked_to_see': subject}
    for key in ('business', 'kind', 'detail'):
        value = str((context or {}).get(key) or '').strip()
        if value:
            question[key] = value[:300]
    payload = json.dumps(question, ensure_ascii=False)
    kwargs = dict(system=_SYSTEM, user=payload, max_tokens=300, images=(image.data,))
    try:
        data = gateway.complete_json(task='review', **kwargs)
    except TypeError:                    # a gateway without task routing
        data = gateway.complete_json(**kwargs)
    if not isinstance(data, dict) or not isinstance(data.get('matches'), bool):
        raise ValueError(f'the vision answer is not {{"matches": true|false, ...}}: {str(data)[:200]}')
    return data


def _context(context: dict | None, requirement_id: str) -> dict:
    """The question's context of one image: the business of the page and what is known of that image."""
    context = context or {}
    return {'business': context.get('business'), **((context.get('images') or {}).get(requirement_id) or {})}


def check_optional(gateway, images, subjects: dict, context: dict | None = None) -> tuple[list, list[dict]]:
    """The images the customer never asked for (the default hero of DECISIONS 5, the owner 2026-11-17: "one main image
    is generated by default ... Optional: a failed generation never fails the build").

    Such an image carries no subject of the customer's own, so `verify` cannot judge it -- and before 2026-11-23 that
    raised and killed the build: three builds in a row died on "without the subject they were made from"
    (bld_7b541f93, bld_4bb6207f, bld_6c8c2d3a), none of which had asked for a picture at all.

    Here nothing is ever raised. An optional image is kept only when it was checked AND matches; otherwise it is
    dropped from the build, with the reason recorded, and the build goes on without it. Dropping is the safe side of
    the gate: an unverified picture is never shown (lens 11 / I-01), and a site without it is still a site.
    Returns (images to keep, verdicts).
    """
    keep, verdicts = [], []
    for img in images:
        subject = (subjects.get(img.requirement_id) or '').strip()
        row = {'requirement_id': img.requirement_id, 'sha256': img.sha256, 'subject': subject, 'required': False}
        if not subject:
            row.update(status='DROPPED', reason='no subject recorded: the customer did not ask for this picture')
            row['why'] = 'no_subject'
            verdicts.append(row)
            continue
        try:
            data = _ask(gateway, img, subject, _context(context, img.requirement_id))
        except (BudgetError, ModelPolicyViolation, BuildDeadline):
            raise                          # a limit of the build (money, calls, time) is never an image verdict
        except Exception as exc:
            logging.getLogger(__name__).warning('IMAGE_MATCH_OPTIONAL_NOT_RUN requirement=%s: %s',
                                                img.requirement_id, exc)
            row.update(status='DROPPED', reason=f'could not be checked: {str(exc)[:200]}')
            row['why'] = 'not_checked'
            verdicts.append(row)
            continue
        row.update(shows=str(data.get('shows') or '')[:200], reason=str(data.get('reason') or '')[:300])
        if data['matches']:
            row['status'] = 'MATCH'
            keep.append(img)
        else:
            row['status'] = 'DROPPED'
            row['why'] = 'mismatch'
        verdicts.append(row)
    return keep, verdicts


def check_secondary(gateway, images, subjects: dict, context: dict | None = None) -> tuple[list, list[dict]]:
    """The pictures the customer asked for that are not the page's main picture: an icon, a picture of one item, a second
    take of the main one (the owner, 2026-11-30: "a mismatch on a decorative or secondary asset must not stop the build").

    Same judgment as `check_optional`, and the same safe side: a picture is kept only when it was checked AND matches;
    otherwise it is left out of the page and the verdict says so, with `left_out: True` and `required: True` (they did
    ask for it, so the customer is told, in plain Hebrew, in the build's evidence -- never a silent drop). Nothing is
    raised. The main picture stays with `verify` (it blocks). Returns (images to keep, verdicts)."""
    keep, verdicts = check_optional(gateway, images, subjects, context)
    # what the customer is told it was: the picture's own subject, or -- when none was recorded -- its alt or purpose
    names = {img.requirement_id: (getattr(img, 'alt', '') or getattr(img, 'purpose', '') or img.requirement_id)
             for img in images}
    for row in verdicts:
        row['required'] = True
        if row['status'] == 'DROPPED':
            row['left_out'] = True
            if row.get('why') == 'no_subject':
                row['subject'] = names[row['requirement_id']]
                row['named_by'] = 'alt_or_purpose'      # not the customer's subject: no question was asked about it
                row['reason'] = 'no subject recorded: this picture cannot be checked, so it is left out'
            purpose = str(next((getattr(i, 'purpose', '') for i in images if i.requirement_id == row['requirement_id']), ''))
            row['picture'] = 'logo' if re.search(r'\bicon\b|logo', purpose, re.I) else 'picture'
    return keep, verdicts


def verify(gateway, images, subjects: dict, context: dict | None = None) -> list[dict]:
    """One verdict per image, for every image given (the plan's own images: their number is the loop's bound). Raises
    ImageDoesNotMatch on a mismatch, or when the check cannot run (an image without the subject it was made from, no
    vision answer, an answer of the wrong shape)."""
    unnamed = [img.requirement_id for img in images if not (subjects.get(img.requirement_id) or '').strip()]
    if unnamed:
        # every generated image is made FROM a subject (image_prompt sets it); one without a subject cannot be checked,
        # and an unchecked image does not pass
        raise ImageDoesNotMatch(f'generated image(s) without the subject they were made from: {", ".join(unnamed)}',
                                evidence={'image_match': [{'requirement_id': r, 'status': 'NOT_RUN',
                                                           'reason': 'no subject recorded'} for r in unnamed]})
    checked = list(images)
    verdicts = []
    for img in checked:
        subject = subjects[img.requirement_id].strip()
        row = {'requirement_id': img.requirement_id, 'sha256': img.sha256, 'subject': subject}
        try:
            data = _ask(gateway, img, subject, _context(context, img.requirement_id))
        except Exception as exc:          # fail closed, loudly: a check that could not run is not a pass
            logging.getLogger(__name__).error('IMAGE_MATCH_NOT_RUN requirement=%s: %s', img.requirement_id, exc)
            row.update(status='NOT_RUN', reason=str(exc)[:300])
            verdicts.append(row)
            raise ImageDoesNotMatch(f'the generated image could not be checked against the request: {str(exc)[:300]}',
                                    evidence={'image_match': verdicts}) from exc
        row.update(status='MATCH' if data['matches'] else 'MISMATCH', shows=str(data.get('shows') or '')[:200],
                   reason=str(data.get('reason') or '')[:300])
        verdicts.append(row)
        if not data['matches']:
            # Michael 2026-11-15: a person must be able to judge the model in seconds -- what was asked, what it saw
            raise ImageDoesNotMatch(f'image_mismatch: asked "{subject}"; the image shows "{row["shows"]}"; '
                                    f'reason: {row["reason"]}', evidence={'image_match': verdicts})
    return verdicts
