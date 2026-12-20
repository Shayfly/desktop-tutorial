"""The page reviewer: the fourth member of the website crew (the owner, 2026-12-11; design `סוכנים טבעיים`, section 3.2 [4]).

After the art director decided the look, the copywriter wrote the words, the platform rendered the page and every fact, and the
page developer wrote the design layer -- and the deterministic gates (contrast, focus, right to left, the design gate, the truth
gate) passed -- the reviewer looks at the finished page, the way a customer would, and answers three questions: can this page be
told to be THIS business's, is there a hierarchy and an order, does it look like a template. It does not edit anything. It
returns a verdict, and when the verdict is `fix` a short list of concrete, bounded fixes, each for one group of the developer's
stylesheet (page_developer.GROUPS). The developer re-writes only the CSS (PageDeveloper.revise_review); copy, facts and the
library's structure are never reachable from here.

  PageReviewer(gateway)         gateway = TaskTaggedGateway(gateway, 'review')  (Opus on the owner's stage plan; the review task
                                must be a different model from the one that wrote the code, task_policy.py)
    .review(payload) -> verdict          ONE call; the answer is validated against SCHEMA, lengths capped; ReviewFailed otherwise

Trust: the answer is MODEL OUTPUT. It is never passed on as an instruction: validate() accepts only the keys of SCHEMA, integer
scores, a closed set of groups and plain prose of bounded length (no markup, braces or control characters), and the developer
receives the fixes as DATA under its own rules (REVIEW_REVISE_SYSTEM), its edits held to the same CSS guard as ever.

Money and bounds: every call is one call through the build's routed gateway (reservation, budget and attempt ledger apply
unchanged), with an explicit MAX_TOKENS; the reviewer keeps its OWN ceiling in code (MAX_CALLS calls, MAX_COST_USD of metered
cost), and MAX_RETURNS bounds the rounds the loop (agents.ContentSiteGenerator._review_rounds) may return the work.

The distinctness metric (`omni_prod.distinctness`, the crew plan's PR 1) is a SEAM, and stays one: its score() judges a set of
different businesses' pages, and one build is one business, so there is no reference set to compare the page with (see
measure_distinctness). `measure_distinctness`'s default raises DistinctnessUnavailable; the loop records that as
{'status': 'NOT_RUN', 'reason': ...} in the evidence and tells the reviewer so; it is never read as "no findings" (CLAUDE.md,
the owner's rule for a reviewer that did not run). Wiring it is a separate, decided change.
"""
from __future__ import annotations

import json
import logging
import re
from decimal import Decimal

from . import page_developer as PD
from ..skills_runtime import NOT_MET, ROLE_PAGE_REVIEWER, crew_guidance, measure_crew
from .agents import SiteContentInvalid, _complete, attempt_cost

_LOG = logging.getLogger(__name__)
SCHEMA = '148ai.design_review/1'
MAX_TOKENS = 3_000                 # a verdict is small; exact_cap makes the router keep it (no stage floor, no widening)
MAX_RETURNS = PD.MAX_REVIEW_RETURNS  # rounds the work may be returned to the developer (the owner, 2026-12-13: five), then the best page ships
MAX_CALLS = MAX_RETURNS + 1        # the first look, and one look after each return (to know whether the return helped)
ROUND_SECONDS = 600                # a round (one look and one return, both streamed) needs about this long: less left, no new round (estimate)
MAX_COST_USD = Decimal('1.50')     # the reviewer's own ceiling per build, measured (the attempt ledger's metered cost)
MAX_FIXES = 6
MAX_PROBLEM_CHARS = 240
MAX_CHANGE_CHARS = 320
SCORES = ('identity', 'hierarchy', 'not_a_template')
PASS_MIN = 6                       # a `pass` needs every score at least this, out of 10
MARKUP_CHARS_PER_BLOCK = 2_500     # what the reviewer reads of one section's markup
MARKUP_CHARS_TOTAL = 36_000        # and of the whole page
MAX_FORCED = 2                     # looks per build in which a measured NOT_MET turns a pass into a fix (the loop's own bound still holds)

_PROSE_REFUSED = re.compile(r'[<>{}`\x00-\x08\x0b-\x1f]')


class ReviewFailed(SiteContentInvalid):
    """The review of one look produced no usable verdict. `reason` is a closed code, in the build evidence: ceiling,
    model_error, malformed, schema, contradicts_metric. The loop keeps the previous best page and says why; it never reads a
    review that did not happen as a pass."""

    def __init__(self, reason: str, message: str, problems=()):
        super().__init__(f'{reason}: {message}', problems)
        self.reason = reason


class DistinctnessUnavailable(RuntimeError):
    """The distinctness metric cannot judge this page (see measure_distinctness)."""


def measure_distinctness(pages: dict[str, str]) -> dict:
    """The seam. Contract of the hook: {path: html} -> {'status': 'pass' | 'fail', 'detail': <JSON-able dict>}. The default
    raises, on purpose. omni_prod.distinctness (PR 1) is on this branch, but its score() judges a SET of different businesses'
    pages against each other (a pair fails when two are too alike), and one build's pages are one business: its index and its
    inner pages would fail each other, and no reference set (which pages, which thresholds for 'a page against the library')
    is decided. Plugging it in is a design decision, not a wire (the owner's task of 2026-12-13, item 4); nothing here stubs it."""
    raise DistinctnessUnavailable('the distinctness metric compares a set of pages and has no reference set for one build\'s page yet; '
                                  'the seam stays NOT_RUN')


SYSTEM = (
    "You are the reviewer of 148AI's website crew. You look at ONE small business's finished page the way its customer would, "
    "and you judge it against the art director's design brief. You are given the brief (the idea, the quote from the customer "
    "it rests on, the signature, the palette, the fonts, what this site will NOT be), the section goals, the page's markup "
    "as rendered (trimmed), the developer's stylesheet by group, and the result of the distinctness metric when it ran.\n"
    "Judge three things, each 0 to 10: identity (could this page be mistaken for another business's: are the brief's idea and "
    "signature actually visible in it), hierarchy (is there an order the eye follows: one thing first, then the next), and "
    "not_a_template (three equal cards, a centred hero over a gradient, a rounded corner on everything are the habits of a "
    "template).\n"
    "You change nothing. You answer with ONE JSON object: {\"schema\": \"148ai.design_review/1\", \"verdict\": \"pass\" or "
    "\"fix\", \"scores\": {\"identity\": n, \"hierarchy\": n, \"not_a_template\": n}, \"fixes\": [{\"group\": \"<one of the "
    "groups you are given>\", \"problem\": \"<what a visitor sees wrong, one sentence>\", \"change\": \"<the concrete change "
    "to the look of that group, one or two sentences>\"}]}.\n"
    "- `pass` only when every score is at least %d and `fixes` is empty. Otherwise `fix`, with 1 to %d fixes, each about the "
    "LOOK (layout, type, colour, spacing, ornament) of one group. Never ask for different words, facts, prices, a new section "
    "or a new colour outside the palette: those are not yours to change.\n"
    "- Plain sentences only: no markup, no braces, no code. The developer decides how to write the change.\n"
    "- If the distinctness metric says `fail`, you may not say `pass`. If it says NOT_RUN, it did not run: say nothing about "
    "it, and judge only what you see." % (PASS_MIN, MAX_FIXES)
)


# ---- what the reviewer reads -----------------------------------------------------------------------------------------
def build_payload(brief: dict, pages: dict[str, str], css: dict[str, str], distinctness: dict, groups: list[str]) -> dict:
    """The one JSON the reviewer is asked about: no fact sheet, no copy document -- the page as rendered, trimmed."""
    seen, total, markup = set(), 0, {}
    for group, items in PD.blocks(pages).items():
        for name, html in items.items():
            if total >= MARKUP_CHARS_TOTAL:
                break
            piece = html[:MARKUP_CHARS_PER_BLOCK]
            total += len(piece)
            markup[f'{group}/{name}'] = piece
            seen.add(group)
    return {
        'design_brief': {k: brief[k] for k in ('idea', 'quote', 'signature', 'palette', 'fonts', 'direction', 'layout',
                                               'hero_art', 'placement', 'not') if k in brief},
        'section_goals': {s['key']: s['goal'] for s in brief.get('sections') or ()},
        'groups': list(groups), 'markup': markup,
        'stylesheet': {g: css.get(g, '') for g in groups},
        'distinctness': distinctness,
        # what the design skills measured on this stylesheet (skills_runtime.measure_crew): facts, not opinions. A NOT_MET
        # is never a pass: review() turns it into a fix.
        'measured': measure_crew(PD.assemble(css), pages),
        'design_skills': crew_guidance(ROLE_PAGE_REVIEWER, 'review')[0].strip(),
        'screenshots': 'none: the page is read as markup and stylesheet (no browser has opened it yet)',
        'shape': {'schema': SCHEMA, 'verdict': 'pass | fix', 'scores': {k: 'integer 0-10' for k in SCORES},
                  'fixes': [{'group': 'one of groups', 'problem': 'text', 'change': 'text'}]},
    }


# ---- what the reviewer says ------------------------------------------------------------------------------------------
def verdict_shape_guard(data) -> None:
    from ..model_gateway import ModelJSONRejected
    if not isinstance(data, dict) or not isinstance(data.get('verdict'), str):
        raise ModelJSONRejected('not a review verdict: no "verdict"', raw='', diagnostic={'reason': 'verdict_shape'})


def _prose(text, limit: int) -> str | None:
    if not isinstance(text, str) or not text.strip() or len(text) > limit or _PROSE_REFUSED.search(text):
        return None
    return ' '.join(text.split())


def validate(data, *, groups, distinctness: dict | None = None) -> tuple[dict | None, list[dict]]:
    """(verdict, problems). The verdict is a NEW dict built from the accepted fields only (an extra key is a problem, never
    carried on); problems are [{'path', 'code', 'why'}] and [] means valid. `groups`: the groups the page has;
    `distinctness`: the metric's record -- a `fail` there makes a `pass` contradictory."""
    problems: list[dict] = []

    def bad(path, code, why):
        problems.append({'path': path, 'code': code, 'why': why})
    if not isinstance(data, dict):
        return None, [{'path': '', 'code': 'NOT_OBJECT', 'why': 'the verdict is not a JSON object'}]
    for extra in sorted(set(data) - {'schema', 'verdict', 'scores', 'fixes'}):
        bad(extra, 'UNKNOWN_KEY', 'a key the schema does not have')
    if data.get('schema') != SCHEMA:
        bad('schema', 'SCHEMA', f'must be {SCHEMA!r}')
    verdict = data.get('verdict')
    if verdict not in ('pass', 'fix'):
        bad('verdict', 'VERDICT', "must be 'pass' or 'fix'")
    scores = data.get('scores')
    clean_scores: dict[str, int] = {}
    if not isinstance(scores, dict) or set(scores) != set(SCORES):
        bad('scores', 'SCORES', f'must be exactly {list(SCORES)}')
    else:
        for k in SCORES:
            v = scores[k]
            if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= 10:
                bad(f'scores.{k}', 'SCORE_RANGE', 'an integer from 0 to 10')
            else:
                clean_scores[k] = v
    fixes = data.get('fixes')
    clean_fixes: list[dict] = []
    if not isinstance(fixes, list):
        bad('fixes', 'FIXES', 'must be a list')
        fixes = []
    elif len(fixes) > MAX_FIXES:
        bad('fixes', 'TOO_MANY', f'{len(fixes)} fixes; at most {MAX_FIXES}')
        fixes = []
    for i, f in enumerate(fixes):
        where = f'fixes[{i}]'
        if not isinstance(f, dict) or set(f) != {'group', 'problem', 'change'}:
            bad(where, 'FIX_SHAPE', 'a fix is exactly {group, problem, change}')
            continue
        if f['group'] not in groups:
            bad(f'{where}.group', 'FIX_GROUP', f'one of {list(groups)}')
            continue
        problem, change = _prose(f['problem'], MAX_PROBLEM_CHARS), _prose(f['change'], MAX_CHANGE_CHARS)
        if problem is None:
            bad(f'{where}.problem', 'NOT_PROSE', f'plain text of 1 to {MAX_PROBLEM_CHARS} characters, no markup or braces')
        if change is None:
            bad(f'{where}.change', 'NOT_PROSE', f'plain text of 1 to {MAX_CHANGE_CHARS} characters, no markup or braces')
        if problem is not None and change is not None:
            clean_fixes.append({'group': f['group'], 'problem': problem, 'change': change})
    if verdict == 'pass':
        if fixes:
            bad('fixes', 'PASS_WITH_FIXES', 'a pass has no fixes')
        low = {k: v for k, v in clean_scores.items() if v < PASS_MIN}
        if low:
            bad('scores', 'PASS_WITH_LOW_SCORE', f'a pass needs every score at least {PASS_MIN}: {low}')
        if (distinctness or {}).get('status') == 'fail':
            bad('verdict', 'CONTRADICTS_METRIC', 'the distinctness metric failed; a pass is not possible')
    elif verdict == 'fix' and not fixes and not any(p['path'].startswith('fixes') for p in problems):
        bad('fixes', 'FIX_WITHOUT_FIXES', 'a fix verdict names at least one fix')
    if problems:
        return None, problems
    return {'schema': SCHEMA, 'verdict': verdict, 'scores': clean_scores, 'fixes': clean_fixes,
            'total': sum(clean_scores.values())}, []


def enforce_measures(verdict: dict, measured: list[dict], groups) -> dict:
    """The measured design checks that are NOT_MET become fixes, and a `pass` becomes a `fix`: a skill's measurement is a fact about
    the stylesheet, and the reviewer's opinion cannot overrule it. The fixes stay inside MAX_FIXES and the groups the page has."""
    failed = [m for m in measured if m.get('status') == NOT_MET]
    if not failed:
        return verdict
    fixes = list(verdict['fixes'])
    for m in failed:
        if len(fixes) >= MAX_FIXES:
            break
        group = m.get('group') if m.get('group') in groups else list(groups)[0]
        problem = _prose(_PROSE_REFUSED.sub('', f"{m['key']}: {m['detail']}"), MAX_PROBLEM_CHARS)
        change = _prose(_PROSE_REFUSED.sub('', m.get('change') or ''), MAX_CHANGE_CHARS)
        if problem and change:
            fixes.append({'group': group, 'problem': problem, 'change': change})
    return {**verdict, 'verdict': 'fix', 'fixes': fixes, 'forced_by': [m['key'] for m in failed]}


class PageReviewer:
    """One call per look, a ceiling in code, every failure a ReviewFailed with a closed reason."""

    def __init__(self, gateway):
        self.gateway = gateway                    # TaskTaggedGateway(gateway, 'review')
        self.calls = 0
        self.forced = 0                           # looks in which a measured NOT_MET overrode the verdict (MAX_FORCED)
        self.skills_loaded: list[str] = []        # the design skills the last look's instruction carried
        self.measures_recorded: list[dict] = []   # what they measured on the last look: {key, status, detail}
        self.usage: list[dict] = []               # every call, measured (site_route.content_usage)

    def spent(self) -> Decimal:
        return sum((attempt_cost(a) for call in self.usage for a in call.get('attempts') or ()), Decimal('0'))

    def review(self, payload: dict, *, groups, distinctness: dict | None = None) -> dict:
        """The validated verdict of one look at the page. Raises ReviewFailed (never returns an unvalidated answer)."""
        from ..model_gateway import ModelGatewayError, ModelJSONRejected
        from ..model_policy import ModelPolicyViolation
        if self.calls >= MAX_CALLS:
            raise ReviewFailed('ceiling', f'the reviewer reached its ceiling of {MAX_CALLS} calls for one build')
        spent = self.spent()
        if spent > MAX_COST_USD:
            raise ReviewFailed('ceiling', f'the reviewer reached its ceiling of ${MAX_COST_USD} for one build (${spent} spent)')
        self.calls += 1
        try:
            data = _complete(self.gateway, system=SYSTEM, user=json.dumps(payload, ensure_ascii=False), max_tokens=MAX_TOKENS,
                             guard=verdict_shape_guard, usage=self.usage, role=f'reviewer_{self.calls}', exact_cap=True)
        except ModelJSONRejected as exc:
            raise ReviewFailed('malformed', str(exc)[:300]) from exc
        except (ModelGatewayError, ModelPolicyViolation, TimeoutError, OSError) as exc:
            # the router joins what every route said into one ModelGatewayError: an answer that was not (our) JSON is told
            # from a provider that failed by the words of the guard and of the JSON parser
            malformed = any(w in str(exc) for w in ('not a review verdict', 'valid JSON', 'JSON root'))
            raise ReviewFailed('malformed' if malformed else 'model_error', f'{type(exc).__name__}: {exc}'[:300]) from exc
        verdict, problems = validate(data, groups=groups, distinctness=distinctness)
        if problems:
            reason = 'contradicts_metric' if any(p['code'] == 'CONTRADICTS_METRIC' for p in problems) else 'schema'
            raise ReviewFailed(reason, '; '.join(f"{p['path']} {p['code']}" for p in problems[:6]), problems)
        measured = payload.get('measured') or []
        self.skills_loaded = [x['key'] for x in crew_guidance(ROLE_PAGE_REVIEWER, 'review')[1]]
        self.measures_recorded = [{k: m[k] for k in ('key', 'status', 'detail')} for m in measured]
        if self.forced < MAX_FORCED and any(m.get('status') == NOT_MET for m in measured):
            self.forced += 1
            verdict = enforce_measures(verdict, measured, groups)
        return verdict
