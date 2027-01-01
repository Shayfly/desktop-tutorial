"""The website crew's reviewer on the code builder: the crew LOOKS at what was built (the owner, 2026-12-14: "the design crew
must be in EVERY build ... Unify the routes into ONE route, done properly. High level"; one-route PR 2).

PR 1 (crew_stage.py) gave the code builder the art director's brief before the architect. Until this stage nobody on the
code builder judged the RENDERED product against that brief: visual QA measures the page, G-APPLE's two reviewers and the
design critic look at it without the brief. Here the crew's reviewer does, AFTER the build passed every gate:

  1. the pictures are visual QA's own screenshots of the version that passed (VisualQAExecutor.last_shots: desktop 1440x900
     and mobile 390x844 first screens; with OMNI_REVIEW_FULL_PAGE=on its whole-page pictures of every page, chosen by
     g_apple.reviewers.full_pictures). No browser is opened here: the screenshots the gates took are the ones judged;
  2. ONE vision call (task 'review': the routed gateway sends a call with images only to a model of
     vision_models.VISION_MODELS, and the answer's model is checked against that list again here) judges them against the
     brief (crew_stage: core.site_brief) and returns a verdict in SCHEMA; a verdict the wrong-answer guard (validate)
     refuses gets ONE correction, then ReviewFailed('schema');
  3. a `fix` verdict is RETURNED to the developer: the build's own repairer (core.repairer, the code builder's developer)
     revises the code with the findings as failures, the candidate goes through the same guards as a repair round (the
     repository transform, the test-edit guard, the plan floor, the pre-flight) and then through the WHOLE verification
     chain again (core.executor: the sandbox build, behaviour, the browser, visual QA, the product review, G-APPLE...).
     A candidate that passes replaces the result and is looked at again; one that fails any gate is not adopted (the
     result stays the version that passed) and the stage stops, saying which gate refused it. At most MAX_RETURNS (2).

Bounds (CLAUDE.md section 3; every loop bounded, every failure loud): MAX_CALLS reviewer calls (6: three looks, one
correction each) and MAX_COST_USD (1.50) of the reviewer's OWN metered cost per build, both checked before each reviewer
call (so the last call may end above 1.50 by what one call costs, its route's retries included). These two bound the
reviewer only. A return (the developer's call and the whole re-verification: G-APPLE's reviewers, the design critic,
click flow...) is bounded by MAX_RETURNS (2) and by the build's own budget and the owner's runaway bound (routed gateway;
pricing.FOUNDER_SAFETY_BUILD_USD), not by the reviewer's 1.50; its spend is measured (returns[].spent). The build's time
limit (core.out_of_time) is read before every return. A review that fails (ceiling, model error, a malformed answer, a model with
no evidence it reads images, a developer or verification error) is recorded as `failed` with its closed reason and logged
at ERROR: it is never read as a pass, and the build ships the last version that passed every gate (as page_reviewer's
loop keeps the best page). A cancel, a deadline or a budget stop is never swallowed (verification_verdict.reraise_control).

The stage starts only after the engine's loop ended (its 'finished' checkpoint). A build resumed from that checkpoint may
have run the review before its worker died: it is not run again (zero reviewer calls; the evidence says why), and the
version the checkpoint holds ships. A build resumed from an earlier checkpoint had not reached the review: it runs.

Scope: OMNI_SITE_CREW_CODE_REVIEW = off | owner (default off; any other value raises; site_content.crew_code_review_mode),
and only where the crew is on the code builder (site_content.crew_code_on: the owner's account) and the art director's brief
exists. With the flag off nothing is installed and the build is byte-identical to one without this module.

Evidence: site_route.crew.review (report()).
"""
from __future__ import annotations

import dataclasses
import hashlib
import html
import json
import logging
import re
import unicodedata
from decimal import Decimal

from . import page_reviewer as PR
from .agents import _complete, attempt_cost
from ..design_system import language_words
from ..stage_routing import begin_repair_round

_LOG = logging.getLogger(__name__)
SCHEMA = '148ai.design_review_shots/1'
ACCEPTANCE_ID = 'CREW-REVIEW'
DESIGN_LOSS_ID = 'DESIGN_LOSS'
MAX_RETURNS = 2                    # the owner's brief for PR 2: at most two returns to the builder
MAX_CORRECTIONS = 1                # per look: one correction of an answer the guard refused, then ReviewFailed('schema')
MAX_CALLS = (MAX_RETURNS + 1) * (1 + MAX_CORRECTIONS)          # 6
MAX_COST_USD = PR.MAX_COST_USD     # 1.50, the crew reviewer's ceiling per build
MAX_TOKENS = PR.MAX_TOKENS
MAX_FINDINGS = PR.MAX_FIXES        # 6
MAX_SEEN = 6
MAX_SEEN_CHARS = 120
MAX_VISIBLE_CHARS = 120
MIN_PROBLEM_WORDS = 4
SOURCE_CHARS = 3_000_000           # what of the product's files is read for the visible-text check
BRIEF_POINTS = ('idea', 'quote', 'signature', 'palette', 'fonts', 'direction', 'voice', 'not')
SCREEN_POINT = 'screen:'
# A finding that could be said of any page judges nothing (the owner, 2026-12-12: "we do not produce generic results").
GENERIC = frozenset({
    'improve the design', 'make it more modern', 'make it look more modern', 'make it pop', 'more polish',
    'needs more polish', 'improve visual hierarchy', 'improve the hierarchy', 'better spacing', 'improve spacing',
    'make it more professional', 'looks generic', 'the design is generic', 'looks like a template',
    'improve the layout', 'make it cleaner', 'make it more attractive', 'improve the look', 'make it nicer',
    'שפר את העיצוב', 'לשפר את העיצוב', 'עיצוב גנרי', 'נראה כמו תבנית', 'לשפר את הריווח', 'להפוך את זה למודרני יותר',
})
RESUMED_FINISHED = ('the build resumed from the checkpoint written when its loop had ended (stage finished): the review '
                    'may already have run on the lost worker, so it is not run again (zero reviewer calls), and the '
                    'version that checkpoint holds ships')

SYSTEM = (
    "You are the design reviewer of 148AI's website crew. A code generator built this product from the art director's "
    "design brief, and it passed every automatic check. You now LOOK at it: the pictures are real screenshots of the built "
    "product, in the order listed in `pictures`, each named by its label. Judge what you SEE against the brief: are the "
    "brief's idea and signature visible, do the palette and the fonts read as the brief chose them, does each screen do the "
    "job the brief gave it, does it avoid what the brief says it will not be, is there an order the eye follows. Score "
    "three things 0 to 10: identity (could this be mistaken for another business's product), hierarchy, not_a_template.\n"
    "You change nothing. Answer ONE JSON object: {\"schema\": \"%s\", \"verdict\": \"pass\" or \"fix\", \"scores\": "
    "{\"identity\": n, \"hierarchy\": n, \"not_a_template\": n}, \"seen\": {\"<picture label>\": [\"<a text you can read in "
    "that picture>\"]}, \"findings\": [{\"picture\": \"<a picture label>\", \"visible_text\": \"<the text of the element, "
    "or the text right next to it, as it appears in the picture>\", \"brief_point\": \"<one of brief_points>\", \"problem\": "
    "\"<what a visitor sees wrong, one sentence>\", \"change\": \"<the concrete change to its look>\"}]}.\n"
    "- `seen`: for EVERY picture, 1 to %d short texts you actually read in it (a heading, a button, a menu item), copied "
    "exactly as they appear (1 or 2 are enough when there are more than four pictures: the answer is short). A "
    "text that is not on the product is refused; a picture of a page that shows only photographs gets an empty list, but each page "
    "on each screen size needs texts from at least one of its pictures.\n"
    "- Every finding points at something visible: its picture, and the visible_text copied exactly from that picture. "
    "Never a finding that could be said of any page ('improve the design', 'make it more modern'). Judge it against the "
    "brief_point you name.\n"
    "- A block of text in another language than the rest of the site, or praise signed by a person who looks invented, is "
    "also a finding: name it.\n"
    "- Only the LOOK (layout, type, colour within the brief's palette, spacing, imagery, ornament). Never ask for "
    "different words, facts, prices, a feature, a screen or a colour outside the palette: those are not yours to change.\n"
    "- `pass` only when every score is at least %d and findings is empty. Otherwise `fix`, with 1 to %d findings, the "
    "most important first.\n"
    "- Plain sentences only: no markup, no braces, no code. Return only the JSON object."
    % (SCHEMA, MAX_SEEN, PR.PASS_MIN, MAX_FINDINGS)
)
CORRECTION = ('Your review has problems a program found (path, code, why). Return the WHOLE corrected review as one JSON '
              'object in the same shape. Copy every text exactly as it appears in the pictures; name only the pictures and '
              'brief_points you were given.')


class ReturnFailed(RuntimeError):
    """A return to the developer that could not complete (the developer's call or the re-verification raised)."""

    def __init__(self, reason: str, message: str):
        super().__init__(f'{reason}: {message}')
        self.reason = reason


# ---- the wrong-answer guard ------------------------------------------------------------------------------------------
# A tag as HTML writes one: a name, then only attributes. `<[^>]*>` also matched from any `<` of code to the next `>`
# (`i<n;i++){...};x=()=>`) and removed the visible texts in between, so a text the reviewer truly read in a picture was
# refused as SEEN_NOT_ON_PAGE and the review failed with `schema`.
# comments are taken out by _without_comments: a pattern for them is quadratic on an unclosed '<!--'
_TAG = re.compile(r'<!doctype[^<>]*>|</?[A-Za-z][\w:-]*(?:\s+[^\s"\'=<>`/]+(?:\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s"\'=<>`]+))?)*\s*/?>',
                  re.I | re.S)
_ESCAPED = re.compile(r'\\u([0-9a-cA-CefEF][0-9a-fA-F]{3})')          # not the surrogates (d800-dfff)


def _without_comments(text: str) -> str:
    """The text with every closed <!-- --> blanked, in one pass; an unclosed one stays as it is written."""
    out, at = [], 0
    while True:
        start = text.find('<!--', at)
        end = text.find('-->', start + 4) if start >= 0 else -1
        if end < 0:
            return ''.join(out) + text[at:]
        out += [text[at:start], ' ']
        at = end + 3


def _without_angles(text: str) -> str:
    """The text with everything from a '<' to the next '>' blanked (what this module read as a tag before 2026-12-27), in
    one pass."""
    out, at = [], 0
    while True:
        start = text.find('<', at)
        end = text.find('>', start + 1) if start >= 0 else -1
        if end < 0:
            return ''.join(out) + text[at:]
        out += [text[at:start], ' ']
        at = end + 1


def norm(text) -> str:
    """Text as compared: entities decoded, tags and marks removed, case folded, every run of non-letters one space."""
    text = html.unescape(_TAG.sub(' ', _without_comments(str(text or ''))))
    text = ''.join(ch for ch in unicodedata.normalize('NFKC', text) if unicodedata.category(ch) != 'Mn')
    return ' '.join(re.sub(r'[\W_]+', ' ', text.casefold()).split())


def product_text(repository: dict) -> str:
    """What a visitor can be shown, as compared: every text file of the product, normalised (bounded)."""
    parts, total = [], 0
    for path in sorted(repository or {}):
        content = repository[path]
        if not isinstance(content, str) or total >= SOURCE_CHARS:
            continue
        piece = content[:SOURCE_CHARS - total]
        total += len(piece)
        parts.append(norm(_ESCAPED.sub(lambda m: chr(int(m.group(1), 16)), piece)))     # Hebrew a script keeps as \uXXXX
        # a quote is on the page under EITHER reading: a tag a script builds in pieces is not a tag to the strict one
        parts.append(norm(_without_angles(piece)))
    return ' ' + ' '.join(parts) + ' '


def _quoted(text: str, limit: int) -> str | None:
    """A text the reviewer copied from a picture: plain, bounded, with at least one letter or digit."""
    clean = PR._prose(text, limit)
    if clean is None or not norm(clean):
        return None
    return clean


def _on_page(text: str, source: str) -> bool:
    return f' {norm(text)} ' in source


INTENT_POINTS = ('navigation', 'components', 'motion')       # keys of brief /2; a /1 brief has none of them


def screen_goals(brief: dict) -> dict:
    """{screen: its job}: the screens the brief lists as `sections` (/1, and a /2 brief as the crew hands it to its readers,
    crew_stage.readers_view, by the customer's screen names); else the sections of each page of a /2 brief. Never both: one screen
    is one point."""
    goals = {s['key']: s['goal'] for s in brief.get('sections') or () if isinstance(s, dict) and s.get('key')}
    if goals:
        return goals
    for page in brief.get('pages') or ():
        goals.update({s['id']: s.get('job', '') for s in (page.get('sections') or () if isinstance(page, dict) else ())
                      if isinstance(s, dict) and s.get('id')})
    return goals


def points_of(brief: dict) -> list[str]:
    return [p for p in (*BRIEF_POINTS, *INTENT_POINTS) if p in brief] + [SCREEN_POINT + k for k in screen_goals(brief)]


def validate(data, *, pictures: list[str], points: list[str], source: str, sent: str,
             groups: dict | None = None) -> tuple[dict | None, list[dict]]:
    """(verdict, problems): the verdict is a NEW dict of the accepted fields only; [] problems means valid.

    The wrong-answer guard: every `seen` text and every finding's visible_text must be text of the built product
    (`source`, product_text); at least one `seen` text must be one the reviewer was NOT sent (`sent`, the normalised
    request): it can only have read it in a picture. A finding names a picture it was shown and a brief point it was
    given; a generic or a repeated finding is refused; a `pass` has no findings and every score at least PR.PASS_MIN."""
    problems: list[dict] = []

    def bad(path, code, why):
        problems.append({'path': path, 'code': code, 'why': why})
    if not isinstance(data, dict):
        return None, [{'path': '', 'code': 'NOT_OBJECT', 'why': 'the review is not a JSON object'}]
    for extra in sorted(set(data) - {'schema', 'verdict', 'scores', 'seen', 'findings'}):
        bad(extra, 'UNKNOWN_KEY', 'a key the schema does not have')
    if data.get('schema') != SCHEMA:
        bad('schema', 'SCHEMA', f'must be {SCHEMA!r}')
    verdict = data.get('verdict')
    if verdict not in ('pass', 'fix'):
        bad('verdict', 'VERDICT', "must be 'pass' or 'fix'")
    scores, clean_scores = data.get('scores'), {}
    if not isinstance(scores, dict) or set(scores) != set(PR.SCORES):
        bad('scores', 'SCORES', f'must be exactly {list(PR.SCORES)}')
    else:
        for k in PR.SCORES:
            v = scores[k]
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 10:
                bad(f'scores.{k}', 'SCORE_RANGE', 'an integer from 0 to 10')
            else:
                clean_scores[k] = v
    seen, clean_seen, read_in_picture = data.get('seen'), {}, False
    if not isinstance(seen, dict) or set(seen) != set(pictures):
        bad('seen', 'SEEN_PICTURES', f'one list per picture, exactly {pictures}')
    else:
        groups = groups or {}          # {picture: (page, viewport)} of the pictures of a page's screens
        for label in pictures:
            texts = seen[label]
            # one picture of screens may hold only photographs; its page on that screen size must be read somewhere
            if not isinstance(texts, list) or not (0 if label in groups else 1) <= len(texts) <= MAX_SEEN:
                bad(f'seen.{label}', 'SEEN_COUNT', f'1 to {MAX_SEEN} texts')
                continue
            kept = []
            for i, t in enumerate(texts):
                q = _quoted(t, MAX_SEEN_CHARS)
                if q is None:
                    bad(f'seen.{label}[{i}]', 'NOT_PROSE', f'plain text of 1 to {MAX_SEEN_CHARS} characters')
                elif not _on_page(q, source):
                    bad(f'seen.{label}[{i}]', 'SEEN_NOT_ON_PAGE', f'{q!r} is not text of this product')
                else:
                    kept.append(q)
                    read_in_picture = read_in_picture or f' {norm(q)} ' not in sent
            clean_seen[label] = kept
        for key in dict.fromkeys(groups.values()):
            mine = [label for label, k in groups.items() if k == key]
            if all(seen.get(label) == [] for label in mine):
                bad(f'seen.{mine[0]}', 'SEEN_PAGE_UNREAD', f'at least one text read in the pictures {mine}')
        if not read_in_picture and not any(p['path'].startswith('seen') for p in problems):
            bad('seen', 'SEEN_NOT_FROM_PICTURES', 'every text you list was in the request you were sent; list texts you '
                                                  'read in the pictures')
    findings, clean_findings, keys = data.get('findings'), [], set()
    if not isinstance(findings, list):
        bad('findings', 'FINDINGS', 'must be a list')
        findings = []
    elif len(findings) > MAX_FINDINGS:
        bad('findings', 'TOO_MANY', f'{len(findings)} findings; at most {MAX_FINDINGS}')
        findings = []
    for i, f in enumerate(findings):
        where = f'findings[{i}]'
        if not isinstance(f, dict) or set(f) != {'picture', 'visible_text', 'brief_point', 'problem', 'change'}:
            bad(where, 'FINDING_SHAPE', 'a finding is exactly {picture, visible_text, brief_point, problem, change}')
            continue
        if f['picture'] not in pictures:
            bad(f'{where}.picture', 'FINDING_PICTURE', f'one of {pictures}')
            continue
        if f['brief_point'] not in points:
            bad(f'{where}.brief_point', 'FINDING_BRIEF_POINT', f'one of {points}')
            continue
        visible = _quoted(f['visible_text'], MAX_VISIBLE_CHARS)
        problem, change = PR._prose(f['problem'], PR.MAX_PROBLEM_CHARS), PR._prose(f['change'], PR.MAX_CHANGE_CHARS)
        if visible is None:
            bad(f'{where}.visible_text', 'NOT_PROSE', f'plain text of 1 to {MAX_VISIBLE_CHARS} characters')
        elif not _on_page(visible, source):
            bad(f'{where}.visible_text', 'FINDING_NOT_VISIBLE', f'{visible!r} is not text of this product')
        if problem is None:
            bad(f'{where}.problem', 'NOT_PROSE', f'plain text of 1 to {PR.MAX_PROBLEM_CHARS} characters')
        elif norm(problem) in GENERIC or len(norm(problem).split()) < MIN_PROBLEM_WORDS:
            bad(f'{where}.problem', 'GENERIC', 'a finding that could be said of any page; say what is wrong HERE')
        if change is None:
            bad(f'{where}.change', 'NOT_PROSE', f'plain text of 1 to {PR.MAX_CHANGE_CHARS} characters')
        elif norm(change) in GENERIC:
            bad(f'{where}.change', 'GENERIC', 'a change that could be asked of any page; say what to change HERE')
        if any(p['path'].startswith(where) for p in problems):
            continue
        key = (f['picture'], norm(visible), norm(problem))
        if key in keys:
            bad(where, 'REPEATED', 'the same finding twice')
            continue
        keys.add(key)
        clean_findings.append({'picture': f['picture'], 'visible_text': visible, 'brief_point': f['brief_point'],
                               'problem': problem, 'change': change})
    if verdict == 'pass':
        if findings:
            bad('findings', 'PASS_WITH_FINDINGS', 'a pass has no findings')
        low = {k: v for k, v in clean_scores.items() if v < PR.PASS_MIN}
        if low:
            bad('scores', 'PASS_WITH_LOW_SCORE', f'a pass needs every score at least {PR.PASS_MIN}: {low}')
    elif verdict == 'fix' and not findings and not any(p['path'].startswith('findings') for p in problems):
        bad('findings', 'FIX_WITHOUT_FINDINGS', 'a fix verdict names at least one finding')
    if problems:
        return None, problems
    return {'schema': SCHEMA, 'verdict': verdict, 'scores': clean_scores, 'seen': clean_seen,
            'findings': clean_findings}, []


def verdict_shape_guard(data) -> None:
    from ..model_gateway import ModelJSONRejected
    if not isinstance(data, dict) or data.get('schema') != SCHEMA or not isinstance(data.get('verdict'), str):
        raise ModelJSONRejected('not a design review of screenshots: no schema or verdict', raw='',
                                diagnostic={'reason': 'review_shape'})


# ---- the pictures ----------------------------------------------------------------------------------------------------
def pictures(visual) -> tuple[tuple, list[dict]] | str:
    """(images, their records) from visual QA's screenshots of the version that passed its check, or the reason there are
    none. The two first screens, or with OMNI_REVIEW_FULL_PAGE=on every page whole (g_apple.reviewers.full_pictures)."""
    if visual is None:
        return 'the verification chain has no visual QA stage: no screenshot of the product exists'
    full = getattr(visual, 'last_full_shots', None)
    if isinstance(full, list) and full:
        from ..g_apple.reviewers import full_pictures
        images, labels, left = full_pictures(full)
        if images:
            records = [{'picture': f"{x['page']} {x['viewport']}" + (f" {x['part']}" if x.get('part') else ''),
                        'page': x['page'], 'viewport': x['viewport'],
                        'whole_page': True, **({'cut': True} if x.get('cut') else {})} for x in labels]
            if left:
                records[-1]['not_shown_after'] = list(left)
            return _hashed(images, records)
    shots = getattr(visual, 'last_shots', None)
    shots = shots if isinstance(shots, dict) else {}
    missing = [v for v in ('desktop', 'mobile') if not shots.get(v)]
    if missing:
        status = (getattr(visual, 'last_visual', None) or {}).get('status')
        return f'visual QA took no {" and no ".join(missing)} screenshot of the version that passed (visual QA {status})'
    viewports = (getattr(visual, 'last_visual', None) or {}).get('viewports') or {}
    records = []
    for v, size in (('desktop', '1440x900'), ('mobile', '390x844')):
        key = (viewports.get(v) or {}).get('screenshot_key')
        records.append({'picture': v, 'viewport': v, 'size': size, 'first_screen': True, **({'key': key} if key else {})})
    return _hashed((shots['desktop'], shots['mobile']), records)


def page_groups(records: list[dict]) -> dict:
    """{picture: (page, viewport)} of the pictures that are a page's screens (validate)."""
    return {r['picture']: (r['page'], r['viewport']) for r in records if r.get('whole_page')}


def _hashed(images, records):
    for image, record in zip(images, records):
        record['sha256'] = hashlib.sha256(image).hexdigest()
        record['bytes'] = len(image)
    return tuple(images), records


# ---- the stage -------------------------------------------------------------------------------------------------------
class WithImages:
    """The crew's measured call (agents._complete, unchanged) with the screenshots added to it: every other attribute -- the
    task tag, the router's recorder and attempt output that _complete measures -- is the gateway's own."""

    def __init__(self, gateway, images: tuple):
        self._inner, self._images = gateway, tuple(images)

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def complete_json(self, **kwargs):
        kwargs['images'] = self._images
        return self._inner.complete_json(**kwargs)


class ShotReviewer:
    """One vision call per look (+ one correction), a ceiling in code, every failure a PR.ReviewFailed with a closed reason."""

    def __init__(self, gateway):
        self.gateway = gateway                       # TaskTaggedGateway(the build's routed gateway, 'review')
        self.calls = 0
        self.usage: list[dict] = []

    def spent(self) -> Decimal:
        return sum((attempt_cost(a) for call in self.usage for a in call.get('attempts') or ()), Decimal('0'))

    def _ask(self, user: str, images: tuple, role: str) -> dict:
        from ..model_gateway import ModelGatewayError, ModelJSONRejected
        from ..model_policy import ModelPolicyViolation
        from ..verification_verdict import reraise_control
        if self.calls >= MAX_CALLS:
            raise PR.ReviewFailed('ceiling', f'the reviewer reached its ceiling of {MAX_CALLS} calls for one build')
        spent = self.spent()
        if spent > MAX_COST_USD:
            raise PR.ReviewFailed('ceiling', f'the reviewer reached its ceiling of ${MAX_COST_USD} for one build (${spent} spent)')
        self.calls += 1
        try:
            data = _complete(WithImages(self.gateway, images), system=SYSTEM, user=user, max_tokens=MAX_TOKENS,
                             guard=verdict_shape_guard, usage=self.usage, role=role, exact_cap=True)
        except ModelJSONRejected as exc:
            raise PR.ReviewFailed('malformed', str(exc)[:300]) from exc
        except (ModelGatewayError, ModelPolicyViolation, TimeoutError, OSError) as exc:
            reraise_control(exc)
            malformed = any(w in str(exc) for w in ('not a design review', 'valid JSON', 'JSON root'))
            raise PR.ReviewFailed('malformed' if malformed else 'model_error', f'{type(exc).__name__}: {exc}'[:300]) from exc
        self._read_images()
        return data

    def _read_images(self) -> None:
        """The model that answered must be one with evidence that it reads images (vision_models): the router already
        refuses the rest; an answer whose model is not known, or not on the list, is not a review of the pictures."""
        from ..vision_models import accepts_images
        call = self.usage[-1] if self.usage else {}
        if not call.get('measured'):
            raise PR.ReviewFailed('not_vision', 'the model that answered is not known (an unmeasured gateway): a review '
                                                'that cannot show it read the pictures is not accepted')
        answered = [a['model'] for a in call['attempts'] if a.get('outcome') == 'ok']
        if not answered or not accepts_images(answered[-1]):
            raise PR.ReviewFailed('not_vision', f'the answer came from {answered[-1:] or "no model"}, which has no '
                                                'evidence that it reads images (vision_models.VISION_MODELS)')

    def review(self, payload: dict, images: tuple, *, pictures_: list[str], points: list[str], source: str,
               look: int, groups: dict | None = None) -> tuple[dict, list[dict]]:
        """(the validated verdict, the correction rounds asked). Raises PR.ReviewFailed."""
        user = json.dumps(payload, ensure_ascii=False)
        sent = ' ' + norm(user) + ' '
        data = self._ask(user, images, f'reviewer_{look}')
        verdict, problems = validate(data, pictures=pictures_, points=points, source=source, sent=sent, groups=groups)
        rounds = []
        for _ in range(MAX_CORRECTIONS):
            if not problems:
                break
            rounds.append({'asked': [{'path': p['path'], 'code': p['code']} for p in problems[:12]]})
            _LOG.info('SITE_CREW_REVIEW_CORRECTION look=%s problems=%s', look, len(problems))
            corrected = json.dumps({**payload, 'instruction': CORRECTION, 'your_review': data, 'problems': problems[:12]},
                                   ensure_ascii=False)
            data = self._ask(corrected, images, f'reviewer_{look}_correction')
            verdict, problems = validate(data, pictures=pictures_, points=points, source=source, sent=sent, groups=groups)
        if problems:
            raise PR.ReviewFailed('schema', '; '.join(f"{p['path']} {p['code']}" for p in problems[:6]), problems)
        return verdict, rounds


def payload_for(brief: dict, records: list[dict], points: list[str]) -> dict:
    return {'design_brief': {k: brief[k] for k in (*BRIEF_POINTS, *INTENT_POINTS) if k in brief},
            **language_words(brief),
            'screen_goals': screen_goals(brief),
            'pictures': [{k: r[k] for k in ('picture', 'viewport', 'size', 'page', 'whole_page', 'first_screen', 'cut',
                                            'not_shown_after') if k in r} for r in records],
            'brief_points': points,
            'shape': {'schema': SCHEMA, 'verdict': 'pass | fix', 'scores': {k: 'integer 0-10' for k in PR.SCORES},
                      'seen': {r['picture']: ['text read in this picture'] for r in records},
                      'findings': [{'picture': 'one picture label', 'visible_text': 'text as it appears there',
                                    'brief_point': 'one of brief_points', 'problem': 'text', 'change': 'text'}]}}


def failures_for(verdict: dict) -> list:
    from ..autonomous_core import AcceptanceFailure
    return [AcceptanceFailure(ACCEPTANCE_ID,
                              f"design review ({f['picture']}) at \"{f['visible_text']}\" [{f['brief_point']}]: {f['problem']}",
                              f"change: {f['change']} Keep everything that already works and every check passing: change "
                              f"the look (styles and markup) only where this finding points; never the words, facts, "
                              f"prices or behaviour.")
            for f in verdict['findings']]


class ReviewStage:
    failures_for = staticmethod(failures_for)          # what a finding says to the developer; the free game's returns (game_free/picture_returns.py) say it for a game

    corrected = False                 # one correction of a refused return a build (_correct)

    def __init__(self, gateway):
        from ..attempt_ledger import TaskTaggedGateway
        self.routed = gateway
        self.reviewer = ShotReviewer(TaskTaggedGateway(gateway, 'review'))
        self.record: dict = {'status': 'installed', 'flag': 'owner', 'max_returns': MAX_RETURNS, 'max_calls': MAX_CALLS,
                             'max_cost_usd': str(MAX_COST_USD)}

    # what the build's routed gateway recorded during a return: the developer's call and every gate's
    def _ledger_mark(self) -> int | None:
        records = getattr(getattr(self.routed, 'recorder', None), 'records', None)
        return len(records) if isinstance(records, list) else None

    def _ledger_since(self, mark) -> dict:
        records = getattr(getattr(self.routed, 'recorder', None), 'records', None)
        if mark is None or not isinstance(records, list):
            return {'measured': False}
        calls = [r for r in records[mark:] if getattr(r, 'kind', None) == 'provider_call']
        cost = sum((Decimal(str(r.metered_cost_usd)) for r in calls if r.metered_cost_usd is not None), Decimal('0'))
        return {'measured': True, 'provider_calls': len(calls), 'metered_usd': str(cost),
                'models': sorted({str(r.model) for r in calls})}

    def run(self, core, result, *, resumed_stage: str | None):
        record = self.record
        if resumed_stage == 'finished':
            record.update(status='not_run', reason=RESUMED_FINISHED, calls=0, result='unchanged')
            _LOG.warning('SITE_CREW_REVIEW_NOT_RUN %s', RESUMED_FINISHED)
            return result
        report = getattr(result, 'report', None)
        if getattr(result, 'status', None) != 'ready' or not getattr(report, 'passed', False):
            record.update(status='not_run', calls=0, result='unchanged',
                          reason=f"the build did not pass its gates (status {getattr(result, 'status', None)!r}): a "
                                 f"product that fails its checks is not yet one to review")
            _LOG.warning('SITE_CREW_REVIEW_NOT_RUN the build did not pass its gates')
            return result
        brief = getattr(core, 'site_brief', None)
        if not isinstance(brief, dict):
            crew = getattr(core, 'site_crew_code', None) or {}
            record.update(status='not_run', calls=0, result='unchanged',
                          reason=f"no design brief on this build (the crew's status: {crew.get('status')!r}): there is "
                                 f"nothing to judge the product against")
            _LOG.warning('SITE_CREW_REVIEW_NOT_RUN no design brief')
            return result
        from ..behavior_acceptance import find_in_chain
        from ..visual_qa import VisualQAExecutor
        visual = find_in_chain(getattr(core, 'executor', None), VisualQAExecutor)
        points = points_of(brief)
        spec, repo = result.spec, dict(result.repository)
        record.update(status='running', looks=[], returns=[], screenshots=[], result='unchanged',
                      shipped_before=_sha(repo), brief=_brief_fingerprint(brief))
        replaced = False
        try:
            for look in range(1, MAX_RETURNS + 2):
                shot = pictures(visual)
                if isinstance(shot, str):
                    if look == 1:
                        record.update(status='not_run', reason=shot)
                        _LOG.warning('SITE_CREW_REVIEW_NOT_RUN %s', shot)
                    else:
                        record.update(status='failed', reason='no_screenshots', detail=shot)
                        _LOG.error('SITE_CREW_REVIEW_FAILED no_screenshots: %s', shot)
                    break
                images, records = shot
                record['screenshots'].extend({'look': look, **r} for r in records)
                labels = [r['picture'] for r in records]
                verdict, corrections = self.reviewer.review(payload_for(brief, records, points), images, pictures_=labels,
                                                            points=points, source=product_text(repo), look=look,
                                                            groups=page_groups(records))
                record['looks'].append({'look': look, 'repository_sha256': _sha(repo), 'pictures': labels,
                                        'verdict': verdict['verdict'], 'scores': verdict['scores'], 'seen': verdict['seen'],
                                        'findings': verdict['findings'], 'corrections': corrections,
                                        'models': _models(self.reviewer.usage[-1])})
                _LOG.info('SITE_CREW_REVIEW look=%s verdict=%s findings=%s scores=%s', look, verdict['verdict'],
                          len(verdict['findings']), verdict['scores'])
                if verdict['verdict'] == 'pass':
                    record['status'] = 'passed'
                    break
                if len(record['returns']) >= MAX_RETURNS:
                    record.update(status='returns_exhausted',
                                  note=f'{MAX_RETURNS} returns made; the last version that passed every gate ships with '
                                       f'these findings open')
                    _LOG.warning('SITE_CREW_REVIEW_RETURNS_EXHAUSTED findings=%s', len(verdict['findings']))
                    break
                out_of_time = getattr(core, 'out_of_time', None)
                if callable(out_of_time) and out_of_time():
                    record.update(status='stopped', reason='time_budget',
                                  note="the build's time limit leaves no room for a return: the findings stay open")
                    _LOG.warning('SITE_CREW_REVIEW_STOPPED time_budget')
                    break
                broke = self.no_budget_for_return(core)
                if broke:
                    record.update(status='stopped', reason='money_budget', note=broke)
                    _LOG.warning('SITE_CREW_REVIEW_STOPPED money_budget: %s', broke)
                    break
                adopted, candidate, new_report = self._return(core, spec, repo, verdict, result)
                if not adopted:
                    adopted, candidate, new_report = self._correct(core, spec, verdict, result)
                if not adopted:
                    record['status'] = 'revision_rejected'
                    _LOG.warning('SITE_CREW_REVIEW_REVISION_REJECTED %s', record['returns'][-1].get('rejected'))
                    break
                repo, report, replaced = candidate, new_report, True
        except PR.ReviewFailed as exc:
            record.update(status='failed', reason=exc.reason, detail=str(exc)[:500])
            _LOG.error('SITE_CREW_REVIEW_FAILED %s: %s', exc.reason, str(exc)[:300])
        except ReturnFailed as exc:
            record.update(status='failed', reason=exc.reason, detail=str(exc)[:500])
            _LOG.error('SITE_CREW_REVIEW_FAILED %s: %s', exc.reason, str(exc)[:300])
        except Exception as exc:      # the stage's own defect: said, never a crash of a build that passed its gates
            from ..verification_verdict import reraise_control
            reraise_control(exc)      # a cancel, a deadline or a budget stop ends the build
            record.update(status='failed', reason='stage_error', detail=f'{type(exc).__name__}: {exc}'[:500])
            _LOG.error('SITE_CREW_REVIEW_FAILED stage_error: %s: %s', type(exc).__name__, str(exc)[:300])
        record.update(calls=self.reviewer.calls, cost_usd=str(self.reviewer.spent()),
                      screenshots_taken=len(record['screenshots']), result='replaced' if replaced else 'unchanged',
                      shipped=_sha(repo))
        if not replaced:
            return result
        return _replaced(result, repo, report)

    def _correct(self, core, spec, verdict: dict, result):
        """One correction of a design return the gates refused (OMNI_SITE_DESIGN_SAFE_REPAIR=owner, a free page, once a
        build): the developer gets its refused version back with what the gates said and the design findings, and the
        correction passes the whole chain or nothing changes."""
        refused = self.__dict__.pop('refused', None)
        if refused is None or not getattr(core, 'design_safe_repair', False) or self.corrected:
            return False, None, None
        out_of_time = getattr(core, 'out_of_time', None)
        if (callable(out_of_time) and out_of_time()) or self.no_budget_for_return(core):
            self.record['returns'][-1]['correction_skipped'] = 'no time or budget left'
            return False, None, None
        self.corrected = True
        candidate, observed = refused
        before = len(self.record['returns'])
        answer = self._return(core, spec, candidate, {**verdict, 'gate_failures': observed}, result)
        for entry in self.record['returns'][before:]:
            entry['correction'] = True
        return answer

    def restore_design(self, core, result):
        """On a free page: what the shipping version lost of the first version's design that no finding asked for is
        recorded; with OMNI_SITE_DESIGN_SAFE_REPAIR=owner it goes back to the developer ONCE, and the answer is adopted
        only when it passes the whole chain and loses less. No gate is loosened; the version that passed ships otherwise."""
        from . import full_page
        from .design_loss import losses, measure
        report = getattr(result, 'report', None)
        if getattr(getattr(core, 'site_route', None), 'reason', None) != full_page.REASON \
                or getattr(result, 'status', None) != 'ready' or not getattr(report, 'passed', False):
            return result
        first = (getattr(getattr(core, 'full_page', None), 'record', None) or {}).get('design_first')
        if first is None:
            self.record['design_loss'] = {'status': 'NOT_MEASURED', 'reason': 'this run did not see the first version'}
            return result
        asked = [f.message for fs in (getattr(core, 'round_failures', None) or {}).values() for f in fs]
        asked += [f"{x['visible_text']} {x['problem']} {x['change']}"
                  for look in self.record.get('looks') or () for x in look['findings']]
        asked = '\n'.join(asked)
        repo = dict(result.repository)
        lost = losses(first, measure(repo), asked)
        note = self.record['design_loss'] = {'status': 'MEASURED', 'lost': lost, 'sent_back': False}
        if not lost or not getattr(core, 'design_safe_repair', False):
            return result
        _LOG.warning('SITE_DESIGN_LOSS count=%s first=%s', len(lost), lost[0])
        out_of_time = getattr(core, 'out_of_time', None)
        broke = 'no time left' if callable(out_of_time) and out_of_time() else self.no_budget_for_return(core)
        if broke:
            note['not_sent'] = broke
            return result

        def less(candidate) -> str:
            still = losses(first, measure(candidate), asked)
            note['after'] = still
            return '' if len(still) < len(lost) else 'the answer restored nothing of the lost design'
        self.record.setdefault('returns', [])
        before = len(self.record['returns'])
        try:
            adopted, candidate, new_report = self._return(core, result.spec, repo, {'lost': lost}, result, accept=less)
        except ReturnFailed as exc:
            note['failed'] = f'{exc.reason}: {exc}'[:300]
            return result
        finally:
            self.__dict__.pop('refused', None)
            for entry in self.record['returns'][before:]:
                entry['design_loss'] = note['sent_back'] = True
        if not adopted:
            return result
        self.record.update(result='replaced', shipped=_sha(candidate))
        return _replaced(result, candidate, new_report)

    def no_budget_for_return(self, core) -> str:
        """Why the build's budget holds no further return; '' = it does. Asked on the owner's full page builds only."""
        from . import full_page
        if getattr(getattr(core, 'site_route', None), 'reason', None) != full_page.REASON:
            return ''
        return full_page.no_budget_for_return(self.routed, self.record.get('returns') or [])

    def no_room_for_the_chain(self, core) -> str:
        """Why the build has no time left to verify the revision the developer just wrote; '' = verify it. The site crew has no such rule."""
        return ''

    def _return(self, core, spec, repo: dict, verdict: dict, result, *, accept=None):
        """One return to the developer: (adopted, candidate, its report). The candidate passes the whole chain or is not
        adopted. Raises ReturnFailed when the developer or the chain raises (a control exception propagates).

        A COPY of one repair round of the engine's loop, AutonomousProductEngine._build in autonomous_core.py (the round
        after `rounds += 1`), kept in step with it by tests/test_site_crew_code_review.py::TheReturnPathGuards (the main
        session's decision on review S1-N2 of #750: copy it, do not refactor the engine's gate code). In the engine's
        order: the failures through the repository transform's redact_text; the developer's patch; the repository
        transform; the test-edit guard and its escalation stop (test_edits.escalate); the plan floor; the fingerprint
        check against every version already verified here (a cycle is not verified twice); the pre-flight; the plan floor
        AGAIN, because the pre-flight may edit the plan (autonomous_core: `lost_in_preflight`); the whole chain. A version
        the chain refuses is not adopted, and the chain's evidence is put back to the version that ships (_chain_state):
        the build's evidence describes what it ships, never the revision it refused."""
        from .. import plan_floor
        from ..repository_patch import apply_patch
        from ..verification_verdict import reraise_control
        n = len(self.record['returns']) + 1
        index = int(getattr(result, 'repair_rounds', 0) or 0) + n     # the round index of its snapshot (round evidence)
        seen = self.__dict__.setdefault('verified', set())             # fingerprints of the versions verified so far
        seen.add(_fingerprint(repo))
        if 'lost' in verdict:
            failures = [f.__dict__ for f in _lost_design(verdict['lost'])]
        else:
            failures = [f.__dict__ for f in self.failures_for(verdict)]
            failures += [f.__dict__ for f in verdict.get('gate_failures', ())]     # a correction (_correct)
        self.__dict__.pop('refused', None)
        transform = getattr(core, 'repository_transform', None)
        if transform is not None and hasattr(transform, 'redact_text'):
            failures = [{k: transform.redact_text(v) if isinstance(v, str) else v for k, v in f.items()} for f in failures]
        entry = {'return': n, 'round_index': index, 'findings_sent': len(failures), 'from_sha256': _sha(repo)}
        self.record['returns'].append(entry)
        mark = self._ledger_mark()
        begin_repair_round(core.repairer, index)    # a round of its own after the engine's: the router counts the round the evidence records
        try:
            patch = core.repairer.repair(spec=spec, repo_summary=core._repair_summary(repo, failures), failures=failures)
        except Exception as exc:
            reraise_control(exc)
            entry.update(spent=self._ledger_since(mark))
            raise ReturnFailed('developer_error', f'{type(exc).__name__}: {exc}'[:300]) from exc
        if not patch:
            entry.update(rejected='the developer returned no change', spent=self._ledger_since(mark))
            return False, None, None
        try:
            candidate = apply_patch(repo, patch, max_total_chars=core.max_repo_chars)     # the build's own ceiling, as in the engine: a free game of the owner may pass 8,000,000 (#905)
        except Exception as exc:                    # the answer was paid: its cost is in the return's report
            reraise_control(exc)
            entry.update(spent=self._ledger_since(mark))
            raise ReturnFailed('developer_error', f'{type(exc).__name__}: {exc}'[:300]) from exc
        if transform is not None:
            candidate = transform(candidate)
        ledger = getattr(core, 'test_edits', None)
        if ledger is not None:
            candidate, refused = ledger.review(repo, candidate)
            if refused:
                entry['test_edits_reverted'] = [r[:200] for r in refused[:4]]
            if ledger.escalate:
                entry.update(rejected=f'the test-edit guard escalated: {ledger.escalate}'[:300],
                             escalated=ledger.escalate[:300], spent=self._ledger_since(mark))
                return False, None, None
        floor = plan_floor.plan_block(repo)
        candidate, lost = plan_floor.enforce(candidate, floor, repo)
        entry['changed'] = sorted(p for p in set(candidate) | set(repo) if candidate.get(p) != repo.get(p))[:20]
        if candidate == repo:
            entry.update(rejected='the revision changed nothing once the guards ran', spent=self._ledger_since(mark))
            if lost:
                entry['plan_restored'] = lost[:8]
            return False, None, None
        fingerprint = _fingerprint(candidate)
        if fingerprint in seen:
            entry.update(rejected='the revision is a version already verified in this build (a cycle): not verified '
                                  'again', spent=self._ledger_since(mark))
            return False, None, None
        late = self.no_room_for_the_chain(core)
        if late:
            entry.update(rejected=late[:300], spent=self._ledger_since(mark))
            return False, None, None
        seen.add(fingerprint)
        state = _chain_state(core.executor)
        try:
            candidate = core._preflight(candidate, spec, index)
            candidate, lost_in_preflight = plan_floor.enforce(candidate, floor, repo)   # the pre-flight may edit the plan
            lost = lost + [x for x in lost_in_preflight if x not in lost]
            if lost:
                entry['plan_restored'] = lost[:8]
            new = core.executor.execute(repository=candidate, spec=spec)
        except Exception as exc:
            _restore(state)
            reraise_control(exc)
            entry.update(spent=self._ledger_since(mark))
            raise ReturnFailed('verification_error', f'{type(exc).__name__}: {exc}'[:300]) from exc
        observed = core._observed_failures(new)
        unwanted = accept(candidate) if accept is not None and new.passed else ''
        if unwanted:
            core._snapshot(index, candidate, new, 'discarded', observed)
        else:
            core._snapshot(index, candidate, new, 'passed' if new.passed else 'discarded', observed)
        entry.update(to_sha256=_sha(candidate), gates_passed=bool(new.passed), spent=self._ledger_since(mark))
        if not new.passed:
            _restore(state)
            entry['rejected'] = 'the revision failed the gates: ' + '; '.join(
                f'{f.acceptance_id}: {f.message}'[:200] for f in observed[:8])
            entry['gate_failures'] = sorted({f.acceptance_id for f in observed})
            entry['evidence'] = 'restored to the version that ships'
            self.refused = (candidate, observed)
            return False, None, None
        if unwanted:
            _restore(state)
            entry.update(rejected=unwanted, evidence='restored to the version that ships')
            return False, None, None
        return True, candidate, new


def _replaced(result, repo: dict, report):
    if dataclasses.is_dataclass(result):
        return dataclasses.replace(result, repository=repo, report=report, full_failures=())
    out = type(result)(**vars(result))
    out.repository, out.report = repo, report
    return out


def _lost_design(lost: list) -> list:
    from ..autonomous_core import AcceptanceFailure
    return [AcceptanceFailure(DESIGN_LOSS_ID, f'the design lost something no check asked you to remove: {what}',
                              'Put it back as it was in the first version of the page. Keep every check passing: fix what '
                              'a check refused another way; never the words, facts, prices or behaviour.')
            for what in lost]


def _fingerprint(repo: dict) -> str:
    """The engine's own fingerprint of a version (AutonomousProductEngine._fingerprint)."""
    from ..autonomous_core import AutonomousProductEngine
    return AutonomousProductEngine._fingerprint(repo)


def _chain_state(executor) -> list:
    """Every executor of the verification chain with its `last_*` attributes: the state the build's evidence reads
    (worker_tasks: visual_evidence, preview_smoke_evidence, browser_check, behavior_evidence, G-APPLE's report...). Taken
    before a revision is verified; _restore puts it back when the revision is not adopted, so that state describes the
    version that ships (review S3 of #750). Every executor reassigns its last_* on each run, so a reference is enough."""
    from ..behavior_acceptance import MAX_CHAIN, ChainTooLong
    out, node = [], executor
    for _ in range(MAX_CHAIN):
        if node is None:
            return out
        attrs = getattr(node, '__dict__', {})
        out.append((node, {k: v for k, v in attrs.items() if k.startswith('last_')}))
        node = attrs.get('_inner')
    if node is None:
        return out
    raise ChainTooLong(f'executor chain longer than {MAX_CHAIN} wrappers while saving its evidence')


def _restore(state: list) -> None:
    for node, saved in state:
        for key in [k for k in vars(node) if k.startswith('last_') and k not in saved]:
            delattr(node, key)                 # state the refused revision's run created
        for key, value in saved.items():
            setattr(node, key, value)


def _sha(repo: dict) -> str:
    from ..workspace import _checksum
    return _checksum(repo)


def _brief_fingerprint(brief: dict) -> str:
    from .design_brief import fingerprint
    return fingerprint(brief)


def _models(call: dict) -> list[str]:
    return [a['model'] for a in call.get('attempts') or () if a.get('outcome') == 'ok']


def install(engine, *, gateway) -> bool:
    """On a code-builder build whose crew is installed (crew_stage.install returned True): the review stage, run by the worker
    after the engine's loop (run())."""
    core = getattr(engine, 'core', engine)
    core.site_crew_review = ReviewStage(gateway)
    _LOG.info('SITE_CREW_REVIEW_INSTALLED builder=code max_returns=%s max_calls=%s', MAX_RETURNS, MAX_CALLS)
    return True


def run(engine, result, *, resumed_stage: str | None = None):
    """The worker's call after engine.build: the result, replaced only by a revision that passed every gate. Nothing (the
    same object back) when the stage is not installed on this build."""
    core = getattr(engine, 'core', engine)
    stage = getattr(core, 'site_crew_review', None)
    if not isinstance(stage, ReviewStage):
        return result
    result = stage.run(core, result, resumed_stage=resumed_stage)
    if resumed_stage == 'finished':
        return result
    try:
        return stage.restore_design(core, result)
    except Exception as exc:      # the check's own defect: said, never a crash of a build that passed its gates
        from ..verification_verdict import reraise_control
        reraise_control(exc)
        stage.record['design_loss'] = {'status': 'FAILED', 'reason': f'{type(exc).__name__}: {exc}'[:300]}
        _LOG.error('SITE_DESIGN_LOSS_FAILED %s: %s', type(exc).__name__, str(exc)[:300])
        return result


def report(core) -> dict | None:
    stage = getattr(core, 'site_crew_review', None)
    if not isinstance(stage, ReviewStage):
        return None
    out = dict(stage.record)
    out['calls'] = stage.reviewer.calls
    out['usage'] = list(stage.reviewer.usage)
    out['cost_usd'] = str(stage.reviewer.spent())
    return out
