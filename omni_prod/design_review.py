"""Design critic (CEO 2026-11-09): a vision model looks at the product the way a senior designer does.

Visual QA measures the page (overflow, contrast, touch size...) but nobody LOOKED at it. After visual QA has
taken its desktop and mobile screenshots, this critic sends both to a vision-capable model (routed like every
other call: the build budget and hard cap apply) with the customer's request and the design skills, and gets
back a score and concrete findings.

No new dead ends ("I don't want to see builds getting stuck"):
  * A `must_fix` counts only when the browser measured its claim on the element it names (visual_qa.verify_claims,
    2026-12-30); otherwise it is a suggestion. The polish round is compared before and after in the same measurements,
    and a worse version is not the one that ships (autonomous_core).
  * Only `must_fix` findings can block, and only ONCE per build: the first time, they become one repair round
    ("design polish"); after that every finding is advisory and recorded.
  * `must_fix` is limited to what a customer would reject at a glance: the page looks empty or broken, text is
    unreadable, an element the customer explicitly asked for is missing or invisible, colours contradict an
    explicit request. Taste is always a suggestion.
  * Any error (no vision route, model outage, unparsable answer) records the reason and passes.

Screenshots are sent to the routed model provider for this review. Rollout: founder builds only
(OMNI_DESIGN_REVIEW=founder, the default; 'all' for everyone; '0' off).
"""
from __future__ import annotations

import json
import re

from .output_continuation import customer_text

DESIGN_FAILURE_ID = 'DESIGN'

_SYSTEM = (
    'You are the senior product designer reviewing a generated product before the customer sees it. You get two '
    'screenshots (first desktop 1440x900, then mobile 390x844) of the first screen, and the customer\'s request. '
    'Judge it as a demanding art director: visual hierarchy (one clear focal point and primary action), spacing and '
    'alignment, typography (sizes, line length, Hebrew/RTL correctness), colour (matches what the customer asked '
    'for, enough contrast, a coherent palette), imagery and polish, and whether the first screen tells a visitor '
    'what this is and what to do. For a game: readability of the play area, controls and score; for a landing '
    'page: offer, trust and the call to action above the fold.\n'
    'Answer ONE JSON object: {"score": <0-100>, "summary": "<one sentence>", "findings": [{"severity": '
    '"must_fix" | "suggestion", "area": "hierarchy|spacing|typography|colour|content|layout|accessibility|brand", '
    '"viewport": "desktop|mobile|both", "problem": "<what a visitor experiences>", "fix": "<concrete CSS/HTML-level '
    'change>"}]}. At most 6 findings, most important first.\n'
    'must_fix ONLY for what a customer would reject at a glance: the page looks empty, broken or unstyled; text is '
    'unreadable; an element the customer explicitly asked for is missing or not visible on the first screen; '
    'colours contradict an explicit request. Everything else, including taste, is a suggestion.\n'
    'Judge against the customer\'s request: a dark background, an asymmetric layout, large empty space or motion the '
    'request asks for is not a defect. Never judge "no animation" from the code or a still picture: use `measurements` '
    '(what stayed invisible in view, broken images, which screens move, what buttons changed) when they are given.\n'
    'A must_fix is measured in a browser before anything is repaired, and one that cannot be measured is only a '
    'suggestion. Give each must_fix a "claim", one of: hidden (an element is missing or invisible), empty (a section or '
    'gallery shows nothing), broken_image, tiny_text, clipped (text cut off), overflow, overlap, low_contrast, '
    'missing_text (words the customer asked for are not on the page; give them in "text", copied from the request), '
    'not_moving (something the customer asked to move is still); a "selector": the CSS selector of that element; and '
    '"page": the page it is on, as the screenshots name it ("/" is the home page).'
)


# what the instruction says the pictures are, and what it says instead when they are the whole site
_FIRST_SCREEN = ('You get two '
                 'screenshots (first desktop 1440x900, then mobile 390x844) of the first screen, and the customer\'s request. ')
_WHOLE_SITE = 'You get pictures of every page of the site, each page whole, and the customer\'s request. '


class DesignCritic:
    def __init__(self, gateway, *, request_text: str = ''):
        self.gateway = gateway
        # request_text_cut: None, or the evidence note of a request longer than the ceiling (logged CUSTOMER_TEXT_CUT)
        self.request_text, self.request_text_cut = customer_text(request_text, where='design_review.request_text')
        self.reviews: list[dict] = []
        self.polish_rounds_used = 0
        self.polish_before = None          # the confirmed claims and measurements the polish round is compared with
        self.polish_compare = None
        self.replaying = False             # autonomous_core: the version before the polish is being checked again

    def review(self, *, spec, shots: dict[str, bytes], full=None) -> dict:
        """`full` (visual QA's whole-page sheets, OMNI_REVIEW_FULL_PAGE=on): the critic gets every page of the site whole
        and is told so; the review says what it saw (`saw`). Without them, the two first screens, as before."""
        images = tuple(shots[v] for v in ('desktop', 'mobile') if shots.get(v))
        labels, system, saw = [v for v in ('desktop', 'mobile') if shots.get(v)], _SYSTEM, None
        if full:
            from .g_apple.reviewers import FULL_SITE, full_pictures
            whole, named, left = full_pictures(full)
            if whole:
                images, labels = whole, named
                system = _SYSTEM.replace(_FIRST_SCREEN, _WHOLE_SITE) + ' ' + FULL_SITE
                if system == _SYSTEM + ' ' + FULL_SITE:
                    raise ValueError('the critic\'s instruction no longer says what the pictures are')
                saw = {'pictures': 'whole pages', 'pages': list(dict.fromkeys(x['page'] for x in named)),
                       'images': len(whole), 'not_shown': left}
        if not images:
            return self._record({'status': 'NOT_RUN', 'reason': 'no screenshots'})
        payload = {
            'customer_request': self.request_text,
            'product': {'title': getattr(spec, 'title', ''), 'summary': getattr(spec, 'summary', ''),
                        'requirements': [r.text for r in getattr(spec, 'requirements', ())][:20]},
            'screenshots': labels,
        }
        if saw:
            payload['not_shown'] = saw['not_shown']
        measured = [{'page': s['page'], 'viewport': s['viewport'], **s['measured']} for s in full or () if s.get('measured')]
        if measured:
            payload['measurements'] = measured
        kwargs = dict(system=system, user=json.dumps(payload, ensure_ascii=False), max_tokens=2500, images=images)
        try:
            if getattr(self.gateway, 'accepts_task_tag', False):
                data = self.gateway.complete_json(task='review', **kwargs)
            else:
                data = self.gateway.complete_json(**kwargs)
        except Exception as exc:
            return self._record({'status': 'NOT_RUN', 'reason': f'{type(exc).__name__}: {exc}'[:300]})
        if not isinstance(data, dict):
            return self._record({'status': 'NOT_RUN', 'reason': 'not a JSON object'})
        findings = []
        for f in (data.get('findings') or [])[:6]:
            if not isinstance(f, dict) or not str(f.get('problem', '')).strip():
                continue
            findings.append({'severity': 'must_fix' if f.get('severity') == 'must_fix' else 'suggestion',
                             'area': str(f.get('area', ''))[:30], 'viewport': str(f.get('viewport', ''))[:10],
                             'problem': str(f.get('problem', ''))[:400], 'fix': str(f.get('fix', ''))[:400],
                             **{k: str(f[k])[:200] for k in ('claim', 'selector', 'text', 'page') if f.get(k)}})
        try:
            score = max(0, min(100, int(data.get('score'))))
        except (TypeError, ValueError):
            score = None
        usage = getattr(self.gateway, 'last_usage', None)
        return self._record({'status': 'REVIEWED', 'score': score, 'summary': str(data.get('summary', ''))[:300],
                             'findings': findings, 'model': getattr(usage, 'model', None), **({'saw': saw} if saw else {})})

    def claims(self, review: dict) -> list[dict]:
        """The must_fix findings that name something a browser can measure (visual_qa.verify_claims), `n` = their place.
        `missing_text` counts only for words the customer's request holds."""
        from .visual_qa import CLAIMS
        asked = []
        for n, f in enumerate(review.get('findings', ())):
            claim, selector, text = f.get('claim'), f.get('selector', ''), f.get('text', '')
            page = f.get('page', '')
            named = re.match(r'\s*(/?[\w%./-]*\.html|/)\s+(\S.*)$', selector)        # "menu.html .card"
            if named:
                page, selector = page or named.group(1), named.group(2)
            if f['severity'] != 'must_fix' or claim not in CLAIMS:
                continue
            if claim == 'missing_text':
                if len(text.strip()) < 2 or ' '.join(text.split()).casefold() not in ' '.join(self.request_text.split()).casefold():
                    continue
            elif not selector:
                continue
            asked.append({'n': n, 'claim': claim, 'selector': selector, 'text': text, 'viewport': f.get('viewport', ''),
                          **({'page': page} if page else {})})
        return asked

    def apply_evidence(self, review: dict, results: list[dict]) -> None:
        """A must_fix stays one only when its claim was confirmed; every other becomes a suggestion that says why."""
        by_n = {r['n']: r for r in results}
        for n, f in enumerate(review.get('findings', ())):
            if f['severity'] != 'must_fix':
                continue
            r = by_n.get(n) or {'state': 'unverifiable', 'measured': 'it names nothing a browser can measure'}
            f['evidence'] = {k: v for k, v in r.items() if k != 'n'}
            if r['state'] != 'confirmed':
                f['severity'], f['was'] = 'suggestion', 'must_fix'

    def _record(self, review: dict) -> dict:
        review['round'] = len(self.reviews) + 1
        self.reviews.append(review)
        return review

    def failures(self, review: dict) -> tuple:
        """The one design-polish round: must_fix findings, the first time only."""
        from .autonomous_core import AcceptanceFailure
        must = [f for f in review.get('findings', ())
                if f['severity'] == 'must_fix' and (f.get('evidence') or {}).get('state') == 'confirmed']
        if not must or self.polish_rounds_used >= 1:
            return ()
        self.polish_rounds_used += 1
        review['polish_round'] = True
        return tuple(AcceptanceFailure(DESIGN_FAILURE_ID, f"design ({f['area']}, {f['viewport']}): {f['problem']}",
                                       f"measured: {f['evidence']['measured']} ({f.get('selector') or f.get('text')}). "
                                       f"fix: {f['fix']}. Keep everything that already works; change styles and "
                                       f"markup only where this finding points.") for f in must[:5])


def install_design_critic(engine, request: dict, prompt: str) -> bool:
    """Founder builds by default (OMNI_DESIGN_REVIEW=founder|all|0)."""
    import os
    from .game_kit.builder import is_game_build
    if is_game_build(request):
        # a game goes through the production verification chain (it has the visual check), but the design critic judges a
        # web page (its must_fix findings ask for "styles and markup only", which the game repairer cannot satisfy) and is a
        # paid vision call: it is never installed on a game, whatever OMNI_DESIGN_REVIEW says (review of #646, B-NEW)
        return False
    mode = os.getenv('OMNI_DESIGN_REVIEW', 'founder').strip().lower()
    if mode in ('0', 'off', 'false', ''):
        return False
    if mode != 'all':
        from .pricing import m5_founder_account
        if not m5_founder_account((request or {}).get('user_id')):
            return False
    from .behavior_acceptance import find_in_chain
    from .visual_qa import VisualQAExecutor
    target = find_in_chain(getattr(engine, 'executor', None), VisualQAExecutor)
    gateway = getattr(getattr(engine, 'repairer', None), 'gateway', None)
    if target is None or gateway is None:
        return False
    from .attempt_ledger import TaskTaggedGateway
    inner = getattr(gateway, '_inner', gateway)
    target.design_critic = DesignCritic(TaskTaggedGateway(inner, 'review'), request_text=prompt)
    return True
