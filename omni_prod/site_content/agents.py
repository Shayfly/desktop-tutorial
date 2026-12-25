"""The content route's three engine parts and its two model agents.

  ContentSpecArchitect   no model call: the content-only floor spec (ProductArchitect._content_only_spec); the worker's
                         wrappers add CUSTOMER-FACTS, the outline, PLATFORM-CHECKS and DESIGN-CONTRACT as today
  ContentSiteGenerator   one ContentAgent call (copy only, one JSON document), validated; up to MAX_CORRECTIONS (3)
                         corrective calls in all -- a whole-document correction for a blocking validation problem, or
                         a rewrite of the named paths for a blocking gate finding inside the copy -- each one logged
                         in the build evidence (site_route.correction_rounds); then the platform renders, runs the
                         gates that judge a page before any sandbox time (each in its own mode: a warn finding goes to
                         the evidence), and writes the repository. The owner, 2026-11-26 (WAREHOUSE 136, option a):
                         one correction and then a failed build was a limit that is not money; it became three
  ContentSiteRepairer    after a failed round: attribute every failure with the OWNER table. Platform -> RepairDeclined
                         ('platform_render_defect'), zero model calls. Customer -> needs_customer_input. Content -> one
                         ContentRepairAgent call that may set ONLY the JSON paths the findings point at; validated,
                         re-rendered; the patch holds content/site.json and public/index.html only
  AdvisoryFilterExecutor the design critic's must_fix and the model reviewer's findings are recorded as library feedback
                         (core.site_feedback) and taken out of the round's failures: never a decline, never a repair
  SiteParityExecutor     the served GET / is the rendered page (cut where the preview cuts it), and the repository
                         holds no other page; a new check, so it enters gate.CALIBRATING (SITE_PARITY) at warn

Blocking invented facts (INVENTED: a price, a number, a count, a channel, a review the customer never gave; and, only
when the SITE_CLAIMS gate is in 'block' mode, the day, person, credential and superlative of the same family) lose
exactly the sentences that state them, deterministically and per leaf, recorded in the evidence ('stripped'), BEFORE any correction is spent on them; a leaf
that cannot be stripped (a required field with one sentence) stays, is reported in 'not_stripped', and never stops
another leaf (strip_invented).

Every loop is bounded (at most MAX_CORRECTIONS corrective calls per generation, one rewrite call per repair round, the
engine's own round bounds), every failure is loud (SiteContentInvalid, SiteRenderDefect, RepairDeclined), and there is
no fallback to the legacy generator once the route was chosen.

Tokens (the owner, 2026-11-26 ~16:10 UTC: "לבטל מגבלה על טוקנים כרגע רק מדידה"): there is no product-chosen
output cap on the content path. Each call asks for its model's own documented maximum (output_maximum: the catalogue's
max_output_tokens; the router then gives each model exactly its own), and every call is MEASURED -- its real input and
output tokens, its metered cost, its model and why it stopped -- into the build evidence (site_route.content_usage:
every call and the build's totals); the same attempts are in the attempt ledger. A call that stops at the model's
maximum is said loudly there (truncated_at_model_maximum, SITE_CONTENT_TRUNCATED in the log). What a correction costs is
that measurement, per build. The money caps stay (the build's reservation and the per-build ceiling, warehouse 136):
the router still authorizes every call against the build's budget.
"""
from __future__ import annotations

import ast
import html as _html
import json
import logging
import re
from dataclasses import replace

from ..autonomous_core import AcceptanceFailure, ExecutionReport, RepairDeclined
from ..preview_smoke import served_cut
from ..domain_registry import domain_by_slug
from ..model_gateway import ModelGatewayError
from ..model_policy import ModelPolicyViolation
from ..repository_patch import FilePatch
from . import facts as Fx
from . import legal as LG
from . import owners as O
from . import render as R
from . import schema as K
from . import validate as V

_LOG = logging.getLogger(__name__)
PREVIEW_CUT = 45_000                  # preview_smoke keeps the first 45,000 characters of GET / for the truth gate
PREPASS_GATES = ('G1', 'G3', 'G10', 'G11', 'HE', 'BRAND', 'SHARE', 'PRO')
# The owner, 2026-11-26 (WAREHOUSE 136, option a): corrective calls per generation -- a fixed, stated bound (CLAUDE.md
# section 3). It was 1. Each round is logged in the build evidence (site_route.correction_rounds) and the bound is
# said there (site_route.correction_bound) and in the failure message.
MAX_CORRECTIONS = 3
# Review S5, narrowed by the owner's order of 2026-11-26 16:10: the only room left is the model's own output maximum.
# The model is told that room and, only when a list would really not fit in it, names the list in the document's
# `shortened`; the evidence records it with the sentence for the customer (site_route.shortened, .shortened_said):
# recorded and returned by the API, on screen once the apps bundle shows it. ESTIMATE: about 2.5 characters of Hebrew
# JSON per token (not measured on a tokenizer here).
CHARS_PER_TOKEN_ESTIMATE = 2.5
_REPO_CATALOG = __import__('pathlib').Path(__file__).resolve().parents[2] / 'infra' / 'worker-host' / 'model-catalog.json'


def hero_art_of(route) -> str | None:
    """The hero drawing the renderer is given: 'none' on the owner's site-art account (no line-art panel), else the brief's choice (None: the direction's)."""
    return 'none' if getattr(route, 'no_line_art', False) else getattr(route, 'hero_art', None)


def output_maximum(gateway) -> int:
    """The model's own documented output maximum to ask for: the largest max_output_tokens of the catalogue the
    gateway routes over (RoutedModelGateway.ranked -- each route is then clamped to ITS model's maximum by
    ranked_routes); with no routed catalogue, the runtime catalogue (OMNI_MODEL_CATALOG_JSON), else the repository's
    (infra/worker-host/model-catalog.json). A catalogue entry without the field counts 8,192, as model_catalog reads it."""
    import os
    ranked = getattr(gateway, 'ranked', None)
    if isinstance(ranked, (list, tuple)) and ranked:
        return max(int(m.max_output_tokens) for m in ranked)
    raw = os.environ.get('OMNI_MODEL_CATALOG_JSON', '').strip()
    items = json.loads(raw) if raw else json.loads(_REPO_CATALOG.read_text(encoding='utf-8'))
    # a stage_only entry (Opus, Fable) serves only the owner's stage plan, never an ordinary call: it does not set the room
    items = [i for i in items if not i.get('stage_only')]
    return max(int(i.get('max_output_tokens', 8192)) for i in items)


_TRUNCATED = ('length', 'max_tokens')


def _measured(gateway, start, role: str, max_tokens: int) -> dict:
    """One content call as the router recorded it: every attempt's model, tokens, metered cost and why it stopped."""
    recorder = getattr(gateway, 'recorder', None)
    records = getattr(recorder, 'records', None)
    if start is None or not isinstance(records, list):
        return {'role': role, 'max_tokens': max_tokens, 'measured': False,
                'why': 'the gateway keeps no attempt records (not a routed gateway)'}
    output = getattr(gateway, 'attempt_output', None) or {}
    attempts = []
    for r in records[start:]:
        if getattr(r, 'kind', None) != 'provider_call':
            continue
        seen = output.get(r.attempt_seq) or {}
        reason, sent, maximum = seen.get('finish_reason'), seen.get('max_tokens_sent'), seen.get('model_maximum')
        failure = str(getattr(r, 'failure_reason', '') or '')
        truncated = reason in _TRUNCATED or any(f'finish_reason={t}' in failure for t in _TRUNCATED)
        # stopped at the model's own maximum, or at a smaller allowance the build's money left (fit_to_budget)
        at_maximum = truncated and (maximum is None or sent is None or int(sent) >= int(maximum))
        attempts.append({'model': r.model, 'outcome': r.outcome, 'input_tokens': r.input_tokens,
                         'output_tokens': r.output_tokens,
                         'metered_cost_usd': None if r.metered_cost_usd is None else str(r.metered_cost_usd),
                         'authorized_cost_usd': None if getattr(r, 'authorized_cost_usd', None) is None else str(r.authorized_cost_usd),
                         'max_tokens_sent': sent, 'model_maximum': maximum, 'finish_reason': reason,
                         'truncated_at_model_maximum': at_maximum,
                         'truncated_at_budget_allowance': truncated and not at_maximum})
        if truncated:
            _LOG.error('SITE_CONTENT_TRUNCATED role=%s model=%s output_tokens=%s max_tokens_sent=%s model_maximum=%s '
                       'at=%s', role, r.model, r.output_tokens, sent, maximum,
                       'model_maximum' if at_maximum else 'budget_allowance')
    return {'role': role, 'max_tokens': max_tokens, 'measured': True, 'attempts': attempts}


def attempt_cost(attempt: dict):
    """What one attempt counts against a crew ceiling: its metered cost, and when the provider reported no usage (the gateway
    then keeps the worst case reserved) the cost the gateway authorized. 0 only when an attempt carries neither number, which
    no gateway attempt does (_measured writes both keys); a hand-made attempt without them counts nothing."""
    from decimal import Decimal
    for key in ('metered_cost_usd', 'authorized_cost_usd'):
        if attempt.get(key) is not None:
            return Decimal(str(attempt[key]))
    return Decimal('0')


def usage_summary(calls: list[dict]) -> dict:
    """The build's content calls and their totals (site_route.content_usage). A total is None when any attempt did not
    report its number -- never a silent 0."""
    attempts = [a for c in calls if c.get('measured') for a in c['attempts']]
    unmeasured = any(not c.get('measured') for c in calls)

    def total(key, cast):
        values = [a[key] for a in attempts]
        if unmeasured or any(v is None for v in values):       # an unmeasured call makes the total unknown, not 0
            return None
        return sum(values) if cast is int else str(sum(cast(v) for v in values))
    from decimal import Decimal
    return {'calls': len(calls), 'attempts': len(attempts), 'unmeasured_calls': sum(1 for c in calls if not c.get('measured')),
            'input_tokens': total('input_tokens', int), 'output_tokens': total('output_tokens', int),
            'metered_cost_usd': total('metered_cost_usd', Decimal),
            'truncated_at_model_maximum': [c['role'] for c in calls if any(a['truncated_at_model_maximum']
                                                                           for a in c.get('attempts', ()))],
            'truncated_at_budget_allowance': [c['role'] for c in calls if any(a['truncated_at_budget_allowance']
                                                                              for a in c.get('attempts', ()))],
            'per_call': calls}


class SiteContentInvalid(RuntimeError):
    """The model's content document is still invalid after its corrections (at most MAX_CORRECTIONS). failure_code
    'site_content_invalid'."""

    def __init__(self, message: str, problems=()):
        super().__init__(message)
        self.problems = [p.to_dict() if hasattr(p, 'to_dict') else dict(p) for p in problems]


SiteRenderDefect = R.SiteRenderDefect

_CONTENT_SYSTEM = (
    "You write the Hebrew copy of a small business's website for 148AI. You write COPY ONLY, as ONE JSON object in "
    "the exact shape you are given; the platform designs and renders the page and fills every fact itself. Rules, "
    "each one checked by a program before anything is shown:\n"
    "- Never write a phone number, e-mail, street address, opening hours, link or price: the platform shows them in "
    "their own places. The customer's text shows them blanked («טלפון», «כתובת» ...); never copy a blanked label.\n"
    "- A price is written only as its reference, right after its own label from prices, e.g. \"ייעוץ ראשון: "
    "@price:1\". Every price in prices is shown at least once, never next to another service, and nothing the "
    "customer priced is called free. A review is never written: testimonials list review references only.\n"
    "- Never name a contact channel the page does not have (WhatsApp only when facts_the_platform_shows has it), a "
    "person, a title, a credential, a city, a day or a rating the customer did not write; never quote anyone.\n"
    "- Every number you write -- in digits or in words (שלושה, עשרים, מאות) -- is one of numbers_you_may_use, as the "
    "customer wrote it, and it counts what that number 'counts' (3 lawyers stay lawyers, a year stays a year). Never "
    "add a year, a count, a percentage, '24/7', a duration or a size ('מאות לקוחות') the customer did not write.\n"
    "- The business name is one of business_names_quoted exactly (or the part of one before its ' – ').\n"
    "- No superlatives or promises no fact supports (מוביל, הטוב ביותר, מס׳ 1, מובטח).\n"
    "- Natural, correct Hebrew: gender and number agreement, no translationese, no filler, no placeholders. Address "
    "visitors in the plural (אתם).\n"
    "- When the customer listed the page's sections, follow what they wrote for each section, in their words where "
    "they gave words (a hero title or a button text in quotes is used as written).\n"
    "- trade_words are this trade's own Hebrew words. Use them to name what the customer wrote, the way the trade "
    "says it; never use one to add a service, a product or a claim the customer did not write.\n"
    "- Respect every bound (characters, items). Leave an optional field out rather than inventing content for it.\n"
    "Return only the JSON object."
)

_CONTENT_CORRECTION = (
    'Your content document has problems a program found (path, code, why). Return the WHOLE corrected document as '
    'one JSON object in the same shape, changing only what the problems require.'
)

_CONTENT_REPAIR_SYSTEM = (
    "You fix specific Hebrew copy strings of a business website for 148AI. You get JSON paths, the current text of "
    "each, and the findings a checker reported. Return ONLY {\"set\": {\"<path>\": \"<new text>\"}} with a new text "
    "for some or all of the given paths -- never another path. The same rules hold: no phone, e-mail, address, hours, "
    "link or price (a price only as its @price:N reference), only numbers the customer wrote, no superlatives, "
    "natural correct Hebrew, the same length bound as the current text allows."
)


def content_shape_guard(data) -> None:
    """A document with no sections object is not a content document: rejected as model output, so the router moves
    on to its next model (the same mechanism as autonomous_agents._code_shape_guard)."""
    from ..model_gateway import ModelJSONRejected
    if not isinstance(data, dict) or not isinstance(data.get('sections'), dict):
        raise ModelJSONRejected('not a content document: no "sections" object', raw='',
                                diagnostic={'reason': 'content_shape', 'keys': sorted(data)[:12] if isinstance(data, dict) else []})


def rewrite_shape_guard(data) -> None:
    from ..model_gateway import ModelJSONRejected
    if not isinstance(data, dict) or not isinstance(data.get('set'), dict):
        raise ModelJSONRejected('not a rewrite: no "set" object', raw='', diagnostic={'reason': 'rewrite_shape'})


def _complete(gateway, *, system: str, user: str, max_tokens: int, guard, usage: list | None = None,
              role: str = 'content', exact_cap: bool = False) -> dict:
    """One measured JSON call. `exact_cap`: the website crew's stages state their own output cap and the routed gateway keeps it
    (no stage floor, no widening). A gateway without `accepts_task_tag` (a plain double) takes no routing instruction, so
    the flag is not sent to it; the cap is then only what that gateway makes of `max_tokens`."""
    kwargs = dict(system=system, user=user, max_tokens=max_tokens)
    if getattr(gateway, 'accepts_task_tag', False):
        kwargs['validate'] = guard
        if exact_cap:
            kwargs['exact_cap'] = True
    records = getattr(getattr(gateway, 'recorder', None), 'records', None)
    start = len(records) if isinstance(records, list) else None
    try:
        data = gateway.complete_json(**kwargs)
        guard(data)                    # a plain gateway has no router to escalate; the shape is still enforced
        return data
    finally:                           # measured on success and on failure alike (the owner: "רק מדידה")
        if usage is not None:
            usage.append(_measured(gateway, start, role, max_tokens))


class ContentAgent:
    """Writes the content document: one call, and corrective calls within the generator's MAX_CORRECTIONS (counted in
    `calls`)."""

    def __init__(self, gateway):
        self.gateway = gateway
        self.calls = 0
        self.usage: list[dict] = []       # every call, measured (site_route.content_usage)

    def write(self, payload: dict) -> dict:
        self.calls += 1
        return _complete(self.gateway, system=_CONTENT_SYSTEM, user=json.dumps(payload, ensure_ascii=False),
                         max_tokens=output_maximum(self.gateway), guard=content_shape_guard, usage=self.usage,
                         role='content')

    def correct(self, payload: dict, doc: dict, problems) -> dict:
        self.calls += 1
        user = json.dumps({**payload, 'instruction': _CONTENT_CORRECTION, 'your_document': doc,
                           'problems': [p.to_dict() for p in problems]}, ensure_ascii=False)
        return _complete(self.gateway, system=_CONTENT_SYSTEM, user=user, max_tokens=output_maximum(self.gateway),
                         guard=content_shape_guard, usage=self.usage, role='correction')


class ContentRepairAgent:
    """Rewrites only the named paths: one call; a path it was not given is refused (the test-edit guard's discipline)."""

    def __init__(self, gateway):
        self.gateway = gateway
        self.calls = 0
        self.usage: list[dict] = []       # every call, measured (site_route.content_usage)

    def rewrite(self, doc: dict, paths: dict[str, str], findings: list[str], sheet) -> dict[str, str]:
        self.calls += 1
        user = json.dumps({'paths': paths, 'findings': findings[:12],
                           'numbers_you_may_use': [{'value': n['value'],
                                                    'counts': 'a year' if n['kind'] == 'year' else n['noun']}
                                                   for n in sheet.numbers],
                           'prices': [p['id'] for p in sheet.prices]}, ensure_ascii=False)
        data = _complete(self.gateway, system=_CONTENT_REPAIR_SYSTEM, user=user,
                         max_tokens=output_maximum(self.gateway), guard=rewrite_shape_guard, usage=self.usage,
                         role='rewrite')
        outside = sorted(set(data['set']) - set(paths))
        if outside:
            raise SiteContentInvalid(f'the rewrite set paths it was not given: {outside}')
        bad = [p for p, v in data['set'].items() if not isinstance(v, str)]
        if bad:
            raise SiteContentInvalid(f'the rewrite gave non-text values for {bad}')
        return dict(data['set'])


# ---- paths ----------------------------------------------------------------------------------------------------------
_STEP = re.compile(r'\.?([A-Za-z_]+)|\[(\d+)\]')


def _steps(path: str) -> list:
    return [m.group(1) if m.group(1) is not None else int(m.group(2)) for m in _STEP.finditer(path)]


def set_path(doc: dict, path: str, value: str) -> dict:
    """A copy of the document with one copy leaf replaced. The path must already exist."""
    out = json.loads(json.dumps(doc, ensure_ascii=False))
    steps = _steps(path)
    node = out
    for s in steps[:-1]:
        node = node[s]
    if not isinstance(node[steps[-1]], str):
        raise SiteContentInvalid(f'{path} is not a copy string')
    node[steps[-1]] = value
    return out


# ---- an invented fact after the one correction ----------------------------------------------------------------------
# route-honesty (bld_3938e570, 2026-11-25): after the one correction, ONE sentence with a price the customer never gave
# (sections.process.lead PRICE_NOT_GIVEN) failed the whole build. A problem of this family says the copy STATES a fact
# the customer did not give; the sentence that states it can be taken out, and nothing has to be written in its place.
# Every other code -- shape, length, Hebrew, a customer fact in the wrong place (FACT_IN_COPY), a real price next to
# the wrong label (PRICE_CONTEXT), a reference, a placeholder, the name -- still fails the build loudly.
INVENTED = ('PRICE_NOT_GIVEN', 'PRICE_CONTRADICTED', 'INVENTED_NUMBER', 'INVENTED_COUNT', 'CHANNEL_NOT_GIVEN',
            'REVIEW_TEXT_WRITTEN', 'UNVERIFIABLE_CLAIM', 'UNSUPPORTED_DETAIL')
if set(INVENTED) - set(V.CODES):                      # a renamed validator code must not leave a dead entry here
    raise RuntimeError(f'INVENTED names codes the validator does not have: {sorted(set(INVENTED) - set(V.CODES))}')
_SENTENCE = re.compile(r'(?<=[.!?])\s+|\s*\n\s*')


def leaf_spec(path: str, outline_titles: dict):
    """The schema spec of one copy leaf (schema.SECTIONS / schema.TOP), or None for a path the schema does not have."""
    steps = _steps(path)
    if len(steps) == 1:
        return K.TOP.get(steps[0]) if steps[0] in ('tagline', 'description') else None
    if len(steps) < 3 or steps[0] != 'sections' or steps[1] not in K.SECTIONS:
        return None
    spec = K.spec_for(steps[1], outline_titles).get(steps[2])
    for s in steps[3:]:
        if isinstance(s, int) and isinstance(spec, K.Lst):
            spec = spec.item
        elif isinstance(s, str) and isinstance(spec, K.Obj):
            spec = spec.fields.get(s)
        else:
            return None
    return spec


def _drop(doc: dict, path: str) -> dict:
    out = json.loads(json.dumps(doc, ensure_ascii=False))
    steps = _steps(path)
    node = out
    for s in steps[:-1]:
        node = node[s]
    del node[steps[-1]]
    return out


def strip_invented(doc: dict, problems, check, outline_titles: dict) -> tuple[dict, list[dict], list[dict]]:
    """(the document, [what was removed and why], [what could not be removed and why]). `check(doc)` is the route's
    validation of a document.

    Per leaf (warehouse 143; bld_a51887eb and bld_e0009a7b: one required FAQ answer stopped the stripper for the whole
    document, so nothing was stripped). A copy leaf is a candidate when every blocking problem on it is of the INVENTED
    family. Only BLOCKING findings are stripped: UNVERIFIABLE_CLAIM and UNSUPPORTED_DETAIL (a day, a person, a
    credential, a superlative) are blocking only while the SITE_CLAIMS gate is in 'block' mode; the gate is CALIBRATING
    (skill_units/gate.py, owner rule: warn only until calibrated) and its checks have false positives against the
    customer's own words (exact substring, other languages), so in warn mode they are recorded and the sentence stays.
    In each candidate, the sentences that carry the finding on their
    own (validated alone in the leaf's place) are removed and the rest kept, in order, joined by a space. A leaf left
    with no sentence is removed when its field is optional (schema: Str(optional=True)); a required one stays as it is
    and is reported (an empty required field is never written). A removal that makes a blocking problem appear that
    was not there before (compared by path, code and reason) is undone and reported. A leaf that cannot be stripped never stops another leaf from being stripped. No text is
    ever written in place of what is removed."""
    copy = dict(V.leaves(doc))
    by_path: dict[str, list] = {}
    for p in problems:
        if p.severity == 'block':
            by_path.setdefault(p.path, []).append(p)
    out, removed, kept_as_is = doc, [], []
    for path in sorted(by_path):
        found = by_path[path]
        other = sorted({p.code for p in found if p.severity == 'block' and p.code not in INVENTED})
        if not any(p.code in INVENTED for p in found):
            continue                                   # only a problem of another family: the correction's, not ours
        if other:
            kept_as_is.append({'path': path, 'codes': sorted({p.code for p in found if p.code in INVENTED}),
                               'why': f'not an invented fact: {", ".join(other)}'})
            continue
        if path not in copy:
            kept_as_is.append({'path': path, 'codes': sorted({p.code for p in found}), 'why': 'not on a copy string'})
            continue
        codes = {p.code for p in found}
        sentences = [s for s in _SENTENCE.split(copy[path]) if s.strip()]
        bad = [i for i, s in enumerate(sentences)
               if any(q.path == path and q.code in codes for q in check(set_path(out, path, s)))]
        if not bad:
            kept_as_is.append({'path': path, 'codes': sorted(codes),
                               'why': f'no single sentence carries {", ".join(sorted(codes))}'})
            continue
        kept = [s for i, s in enumerate(sentences) if i not in bad]
        entry = {'path': path, 'codes': sorted(codes), 'why': [p.why for p in found][:3],
                 'removed': [sentences[i][:300] for i in bad], 'field_removed': not kept,
                 'severity': 'block'}
        if kept:
            trial = set_path(out, path, ' '.join(kept))
        elif getattr(leaf_spec(path, outline_titles), 'optional', False):
            trial = _drop(out, path)
        else:
            kept_as_is.append({'path': path, 'codes': sorted(codes),
                               'why': 'required: removing its only sentence would leave it empty'})
            continue
        was = {(q.path, q.code, q.why) for q in V.blocking(check(out))}
        new = sorted({f'{q.path} {q.code}' for q in V.blocking(check(trial)) if (q.path, q.code, q.why) not in was})
        if new:
            kept_as_is.append({'path': path, 'codes': sorted(codes),
                               'why': 'removing it makes a new problem: ' + '; '.join(new[:3])})
            continue
        out = trial
        removed.append(entry)
    return out, removed, kept_as_is


def _norm(text: str) -> str:
    return ' '.join(_html.unescape(str(text)).replace(' ', ' ').split())


def shown_leaves(doc: dict, sheet) -> list[tuple[str, str]]:
    """(path, the text as the page shows it) of every copy leaf: references replaced by the customer's spans."""
    out = []
    for path, text in V.leaves(doc):
        try:
            out.append((path, _norm(R._sub(text, sheet))))
        except R.SiteRenderDefect:
            out.append((path, _norm(text)))
    return out


_WHERE = re.compile(r"""'where': ('(?:[^'\\]|\\.)*'|"(?:[^"\\]|\\.)*")""")


def snippets(failure: dict) -> list[str]:
    """The page text a failure points at: each finding's 'where' (skill gates), else the text after the finding's
    label (the truth gate's claims, a placeholder)."""
    message = str(failure.get('message', ''))
    found = []
    for m in _WHERE.finditer(message):
        try:
            found.append(str(ast.literal_eval(m.group(1))))
        except (ValueError, SyntaxError):
            continue
    if not found and ': ' in message:
        tail = message.split(': ', 2)[-1]
        found = [x.strip(" '\"") for x in re.split(r',\s*|;\s*', tail) if len(x.strip()) >= 4]
    return [s for s in (_norm(x) for x in found) if len(s) >= 3]


def attribute(failures: list[dict], doc: dict, sheet) -> tuple[dict[str, list[str]], list[dict]]:
    """({path: [finding messages]}, failures that point at no copy leaf). A finding is located in a model-written
    string only; one that points at a platform-filled slot or a fixed UI string ('דלגו לתוכן', 'שם מלא') is not
    the model's and stays unattributed."""
    leaves = shown_leaves(doc, sheet)
    paths: dict[str, list[str]] = {}
    missed = []
    for f in failures:
        hit = set()
        for s in snippets(f):
            for path, text in leaves:
                if s in text or (len(text) >= 8 and text in s):
                    hit.add(path)
        if not hit:
            missed.append(f)
        for path in sorted(hit):
            paths.setdefault(path, []).append(str(f.get('message', ''))[:400])
    return paths, missed


# ---- the architect ------------------------------------------------------------------------------------------------------
BRIEF_REQUIREMENT = 'DESIGN-BRIEF'      # the spec carries the art director's brief (a non-mandatory requirement): a resume reads it


class ContentSpecArchitect:
    """The content-only floor (ProductArchitect._content_only_spec); no model call of its own. Records the build prompt. With
    the website crew on, the art director's one call runs here first (ContentSiteGenerator.crew_step) and the spec carries
    its brief and its contract."""

    def __init__(self, core, route):
        self.core, self.route = core, route

    generator = None            # set by install(): the website crew's step runs before the spec is written

    def create_spec(self, prompt, *args, **kwargs):
        from ..product_architect import ProductArchitect
        self.core.site_prompt = prompt
        brief = None
        if getattr(self.generator, 'art_director', None) is not None:
            from ..g_apple import contract as GC
            before = getattr(self.core, 'design_contract', None)
            brief = self.generator.crew_step(self.route)
            now = self.route.contract
            if before is not None and before['fingerprint'] != now['fingerprint']:
                # the build prompt carries the table's contract block (g_apple.install); the spec is written from the
                # contract the page is rendered with, never from the one the brief replaced
                prompt = prompt.replace(GC.rules(before), GC.rules(now))
                self.core.site_prompt = prompt
        spec = ProductArchitect._content_only_spec(prompt, self.route.title)
        if brief is not None:
            from ..product_spec import ProductSpec
            data = spec.to_dict()
            data['requirements'].append({'id': BRIEF_REQUIREMENT, 'kind': 'quality', 'mandatory': False,
                                         'text': 'The art director\'s design brief this page is built from (JSON):\n'
                                                 + json.dumps(brief, ensure_ascii=False, sort_keys=True)})
            spec = ProductSpec.from_dict(data)
        return spec


# ---- the generator ------------------------------------------------------------------------------------------------------
def _gate_failure(gate: str, f: dict) -> dict:
    from ..skill_units import manifest
    return {'acceptance_id': f"gate-{gate}-{f['unit']}",
            'message': f"{f['code']} ({manifest(f['unit'])['name']}) on {f['page']}: " + '; '.join(map(str, f['findings'])),
            'evidence': ''}


def prepass(core, route, html: str, sheet, pages: dict | None = None) -> dict:
    """The gates that judge a page, on the rendered page, before any sandbox time: {'block': [...], 'warn': [...]},
    each failure with its owner. A gate's mode decides (skill_units.gate.mode): a warn finding never blocks.
    `pages`: the other pages of a multi-page site ({repository path: html}); every gate then judges every page."""
    from ..g_apple import static as S
    from ..skill_units import gate as G
    from ..skills_runtime import _invented_contact
    out = {'block': [], 'warn': []}
    every = {R.PAGE: html, **(pages or {})}
    crew = _developer(core) is not None                  # the website crew: the look's findings are the developer's (owners.py)
    for gate in PREPASS_GATES:
        mode = G.mode(gate)
        if mode == 'off':
            continue
        result = G.check(gate, every)
        for f in result['failures']:
            failure = _gate_failure(gate, f)
            out['block' if mode == 'block' else 'warn'].append({**failure, 'owner': O.owner_of(failure['acceptance_id'], crew=crew)})
    apple_mode = G.mode('APPLE')
    if apple_mode != 'off':
        for path, text in every.items():
            for f in S.check(text, route.contract):
                where = f.get('where') or 'the page'
                out['block' if apple_mode == 'block' else 'warn'].append(
                    {'acceptance_id': 'gate-APPLE', 'evidence': '', 'owner': O.owner_of('gate-APPLE', crew=crew),
                     'message': f"{f['code']} at {where if path == R.PAGE else f'{where} ({path})'}: {f['why']}"})
    # the truth gate, as the REVIEW stage will run it: on the page as served (the transform's data URIs in, cut at
    # 45,000 characters, preview_smoke) -- and on the whole page, so copy beyond the cut is still checked here
    transform = getattr(core, 'repository_transform', None)
    served = transform({R.PAGE: html})[R.PAGE] if callable(transform) else html
    # the other pages of a multi-page site, as served too (each page is transformed by itself, like the home page)
    whole = {R.PAGE: served, **(transform(dict(pages)) if callable(transform) and pages else (pages or {}))}
    from ..fact_canon import build_canon, needs_customer_input
    canon = build_canon(route.prompt)
    seen = set()
    # (the served cut is what the review stage reads: up to the last complete section, never a fact cut in half --
    # preview_smoke.served_cut, which the route switches on for its preview stage in site_content.install)
    for label, ctx in (('served cut', {'request': route.prompt, 'canon': canon,
                                       'rendered_pages': {'/': served_cut(served)}}),
                       ('whole page', {'request': route.prompt, 'canon': canon})):
        # the whole-page pass reads every page of a multi-page site: a fact on an inner page is checked like one on the home page
        for f in _invented_contact({p: whole[p] for p in every} if label == 'whole page' else {R.PAGE: served}, ctx):
            if f.severity != 'blocking':
                continue
            message = f'QA review ({f.skill}): {f.problem}'
            if message in seen:
                continue
            seen.add(message)
            listed = bool(needs_customer_input([message], route.prompt))
            owner = O.review_owner(message, source='static', missing_listed=listed)
            out['block'].append({'acceptance_id': 'REVIEW', 'message': message, 'evidence': f'truth gate on the {label}',
                                 'owner': owner})
    return out


def skipped_report(skipped: list[tuple[str, str]], lib_skipped: list[str], offered: dict, doc: dict) -> list[str]:
    """Every section the page does not show, each with its reason: the sections never offered (schema.offered_sections
    says why), and every section the library left out -- an offered optional section the model did not write, a
    numbers strip whose numbers are all in the hero panel, the library's own notes ('about.facts:...'). A section the
    library left out with no known reason is a platform defect, raised: never an unexplained gap."""
    said = {k for k, _ in skipped}
    given = doc.get('sections') or {}
    out = [f'{k}: {why}' for k, why in skipped]
    for s in lib_skipped:
        if ':' in s:
            out.append(s)
        elif s in said:
            continue
        elif offered.get(s) == 'optional' and s not in given:
            out.append(f'{s}: offered, the model left it out')
        elif s == 'stats' and 'stats' in given:
            out.append('stats: every number is already shown in the hero panel')
        else:
            raise SiteRenderDefect(f'the section library left out {s!r} with no known reason')
    return out


_LIST_NAMES = {'stats.items': 'המספרים', 'services.items': 'השירותים', 'about.paragraphs': 'הפסקאות על העסק',
               'about.facts': 'העובדות על העסק', 'process.steps': 'שלבי העבודה', 'faq.items': 'השאלות הנפוצות',
               'testimonials.items': 'ההמלצות', 'pricelist.groups': 'קבוצות המחירון', 'contact.topics': 'נושאי הפנייה'}


def shortened_said(s: dict) -> str:
    """A list the model shortened to fit one answer, in the customer's words (Hebrew: the route's pages are Hebrew)."""
    return (f'ברשימת {_LIST_NAMES[s["list"]]} נכנסו פחות פריטים ממה שכתבתם ({s["left_out"]} לא נכנסו), כי כל התוכן '
            'לא נכנס בתשובה אחת של המודל. אפשר לבקש שינוי ולהוסיף אותם.')


STRUCTURE_ID = 'gate-SITE_STRUCTURE'


def _site_kind(route) -> str | None:
    return getattr(route, 'site_kind', None)


def _pack(route) -> dict:
    """The motion pack's keyword for a render: {'motion_pack': True} on the owner's flagged build, {} for every other build (the render call is then
    exactly the one main makes)."""
    return {'motion_pack': True} if getattr(route, 'motion_pack', False) is True else {}


def _fluid(route, design_css, render):
    """render(design_css). With OMNI_SITE_TABLET on, the page is rendered again when its stylesheet fixes a width that may shrink between a phone and
    a desktop (fluid_widths.py). A defect of that rewrite leaves the page as the developer wrote it."""
    page = render(design_css)
    if not design_css or getattr(route, 'fluid_widths', False) is not True:
        return page
    from .fluid_widths import fluid
    try:
        css = fluid(design_css, page.every.values() if isinstance(page, R.Rendered) else [page[0]])
    except Exception:        # noqa: BLE001 -- the page that stands is the one main ships
        _LOG.exception('SITE_FLUID_WIDTHS_FAILED')
        return page
    return page if css == design_css else render(css)


def _render_site(doc, sheet, route, design_css=None):
    return _fluid(route, design_css, lambda css: _site_page(doc, sheet, route, css))


def _site_page(doc, sheet, route, design_css=None):
    return R.render_site(doc, sheet, route.contract, site_kind=_site_kind(route), expect_fp=route.contract_fp,
                         direction=route.direction, year=route.year, outline_titles=route.outline_titles,
                         legal=route.domain is not None, placement=route.placement, order=route.order,
                         windows=route.windows, hero_art=hero_art_of(route), design_css=design_css,
                         **_pack(route))


def _developer(core):
    """The website crew's page developer of this build (OMNI_SITE_CREW=owner), else None. Read by type: a double's
    auto-attribute is never a developer."""
    from .page_developer import PageDeveloper
    dev = getattr(getattr(core, 'generator', None), 'developer', None)
    return dev if isinstance(dev, PageDeveloper) else None


def check_structure(core, files: dict, site) -> None:
    """The structure gate on the files the route is about to write (render.structure): every planned page, the menu on
    each, every internal link, every planned picture. It is said in the evidence (site_route.site) and kept for the
    rounds (core.site_rendered); a finding is the platform's own defect and stops the build here, before any sandbox
    time -- never a site with a page or a link missing."""
    report = core.site_report
    route = core.site_route
    if _site_kind(route) is None:
        return
    core.site_rendered = site
    if site.plan is None:
        report['site'] = {'kind': route.site_kind, 'why': route.site_why, 'pages': None, 'one_page': site.why_one_page}
        return
    result = R.structure(files, site)
    report['site'] = {'kind': route.site_kind, 'why': route.site_why,
                      'pages': [{'id': p['id'], 'file': p['file'], 'label': p['label'], 'sections': list(p['sections']),
                                 'teasers': dict(p['teasers'])} for p in site.plan['pages']],
                      'structure': result}
    _LOG.info('SITE_STRUCTURE kind=%s pages=%d links=%d images=%d findings=%d', route.site_kind, len(result['pages']),
              result['links'], result['images'], len(result['findings']))
    if result['findings']:
        raise SiteRenderDefect('the site\'s structure is not its plan: ' + '; '.join(result['findings'][:8])[:1500])


def _record_legal(core, produced) -> None:
    """The sha256 of the legal page this route just wrote: the review spares exactly that text (skills_runtime)."""
    if LG.LEGAL_PAGE in produced:
        import hashlib
        core.site_legal_written = {LG.LEGAL_PAGE: hashlib.sha256(produced[LG.LEGAL_PAGE].encode('utf-8')).hexdigest()}


def _plan_has_pages(kind: str) -> bool:
    from ..section_library import site_plan as SP
    return bool(SP.DATA['kinds'][kind]['pages'])


def _stated_colours(route) -> dict:
    """{palette role: colour} the customer stated, which the website crew's palette must keep: what the table's page would
    have kept, colour for colour. A brief that states the whole palette (route.contract_source 'brief') keeps its primary,
    page and text AS THE CONTRACT USES THEM (the contract moves a primary that fails contrast on that page, so the
    customer's unmoved colour could never pass); any other brief keeps the roles its colour answer decided
    (colour_roles.roles: a stated near-white or near-black page, the primary, the accent, the page a "dark"/"light" word
    picks) and, when it keeps the page too, the primary the contract moved for it. A source of the category's own colours
    stated nothing."""
    from .. import vertical_palettes as VP
    t = route.contract['tokens']
    if route.contract_source == 'brief':
        return {'primary': t['--color-primary'], 'background': t['--color-bg'], 'ink': t['--color-text']}
    if route.contract_source == 'brief-primary+category' or str(route.contract_source).startswith('category+'):
        _, colours = VP.palette_for(route.palette_category)
        out = R.stated_roles(route.prompt, colours, VP.variants_for(route.palette))
        if 'background' in out:
            out['background'] = t['--color-bg']
            if 'primary' in out:
                out['primary'] = t['--color-primary']
        return out
    return {}


class ContentSiteGenerator:
    def __init__(self, core, agent: ContentAgent, repair_agent: ContentRepairAgent, art_director=None, developer=None,
                 reviewer=None):
        self.core, self.agent, self.repair_agent = core, agent, repair_agent
        self.reviewer = reviewer                  # the crew's page reviewer: returns the finished page for fixing (page_reviewer.py)
        self.distinctness = None                  # the distinctness seam (page_reviewer.measure_distinctness when None)
        self.art_director = art_director          # the website crew's (OMNI_SITE_CREW=owner); None: the table decides, as ever
        self.developer = developer                # the crew's page developer: writes the page's design layer (page_developer.py)

    def _payload(self, route, sheet, offered, brief=None) -> dict:
        from ..section_library import LAYOUTS
        from ..skill_units import gate as G
        # a generator built without its agent (tests/test_domain_registry builds one with __new__) has no routed
        # gateway: output_maximum then reads the runtime or repository catalogue, as for any unrouted gateway
        gateway = getattr(getattr(self, 'agent', None), 'gateway', None)
        # a palette's name is a trade's ('counsel'): the model is given it only for a business the brief names, so the
        # neutral palette of an unnamed business never reads as "a law firm" (bld_3938e570)
        named = getattr(route, 'category', None) is not None
        out = {'request': sheet.for_model(), 'palette': route.palette if named else None,
                'direction': route.direction, 'voice': route.voice,
                'trade_words': list(getattr(route, 'domain_words', None) or []),
                'schema': K.schema_for_model(offered, route.outline_titles, name_given=bool(sheet.name),
                                             layouts=LAYOUTS),
                'checks': G.rules_text(('HE', 'G10', 'BRAND')),
                'output_room': {'characters': int(output_maximum(gateway) * CHARS_PER_TOKEN_ESTIMATE),
                                'rule': (
                    'Your whole answer must stay under about this many characters. If it would not: shorten '
                    'descriptions first; if a list must still be shorter, keep the customer\'s own items first, never '
                    'leave out a price, and name each list you shortened in "shortened" with how many items it leaves '
                    'out.')}}
        if brief is not None:
            # the website crew: the copywriter reads the art director's idea, the job of each section and the voice, and
            # the list of what this site will not be. The rules above (facts, numbers, no superlatives) are unchanged.
            # the system prompt is the same with the crew off (byte for byte), so the instruction travels with the brief
            out['design_brief'] = {'how_to_use': 'the art director\'s brief: write each section toward its goal and in this '
                                                 'voice, so the page is this one idea; it is never copy to quote and adds no '
                                                 'fact: every rule above still holds',
                                   'idea': brief['idea'], 'voice': brief['voice'], 'this_site_will_not_be': brief['not'],
                                   'signature': brief['signature'],
                                   'section_goals': {s['key']: s['goal'] for s in brief['sections']}}
        return out

    def _art_direct(self, route, sheet, offered, restored: dict | None = None) -> dict:
        """The design brief (art_director, design_brief), applied to the route: its contract replaces the table's (and the
        G-APPLE gate is re-locked to it), and its direction, voice, placement, hero drawing and, when the customer did not
        list the page's sections, section order are the route's. The brief's own words and what was done with them go to
        the evidence (site_route.crew), also when the brief is refused: DesignBriefInvalid propagates, never a fallback to
        the table. Returns the brief."""
        from ..g_apple import contract as GC
        from ..g_apple import relock
        from ..section_library import placement_for
        from . import art_director as AD
        from . import design_brief as DB
        director, report = self.art_director, self.core.site_report
        locked = _stated_colours(route)
        fixed = list(route.order) if route.order else None

        def check(candidate):
            return DB.validate(candidate, sheet=sheet, offered=offered, script=route.script, fixed_order=fixed, locked=locked,
                               language=restored is not None or director.language)
        crew = report['crew'] = {'schema': DB.SCHEMA, 'locked_colours': locked, 'rounds': director.rounds}
        if restored is not None:
            # a build resumed from its spec checkpoint: the brief the spec carries is the one, never a second call (a second
            # brief would make the spec name one contract and the page another)
            problems = check(restored)
            crew.update(restored_from_spec=True, calls=director.calls)
            if problems:
                crew['problems'] = problems
                raise SiteRenderDefect(f'the design brief stored in the spec no longer validates: {problems[:3]}')
            brief = restored
        else:
            brief = self._ask_director(director, route, sheet, offered, locked, check, crew)
        try:
            contract, source = DB.compile_contract(brief, route.prompt)
        except GC.ContractError as exc:
            crew.update(calls=director.calls, brief=brief, defect=str(exc)[:500])
            raise SiteRenderDefect(f'the design brief cannot be locked as a contract: {exc}') from exc
        return self._apply_brief(route, brief, contract, source, fixed, crew, director)

    @staticmethod
    def _ask_director(director, route, sheet, offered, locked, check, crew) -> dict:
        from . import art_director as AD
        try:
            return director.direct(AD.build_payload(route, sheet, offered, locked=locked, script=route.script), check=check,
                                   approved=route.prompt)
        except Exception as exc:                  # a refused brief, or the gateway's own error: the calls made are recorded
            crew.update(calls=director.calls, **({'problems': exc.problems} if isinstance(exc, AD.DesignBriefInvalid)
                                                 else {'error': type(exc).__name__}))
            raise

    def _apply_brief(self, route, brief, contract, source, fixed, crew, director) -> dict:
        """The brief, applied to the route and the gate (relock); the evidence says what was replaced."""
        from ..section_library import placement_for
        from ..g_apple import relock
        from . import design_brief as DB
        before = {'contract': route.contract_fp, 'palette': route.palette, 'direction': route.direction,
                  'font_pair': route.font_pair, 'order': route.order, 'placement': route.placement}
        route.contract, route.contract_fp, route.contract_source = contract, contract['fingerprint'], source
        route.direction, route.voice, route.hero_art = brief['direction'], brief['voice'], brief['hero_art']
        route.font_pair = f"{source}:{brief['fonts']['display']}+{brief['fonts']['body']}"
        route.placement = placement_for({'placement': brief['placement']}, Fx.customer_text(route.prompt))
        if fixed is not None:
            order_applied = 'customer_outline'              # the customer listed the page: the brief kept that order
        elif _site_kind(route) is not None and _plan_has_pages(_site_kind(route)):
            order_applied = 'site_plan'                      # a multi-page site's plan governs its pages' order (a landing page has none)
        else:
            route.order, order_applied = [s['key'] for s in brief['sections']], 'brief'
        relocked = relock(self.core, contract, source)
        self.core.site_brief = brief
        crew.update(calls=director.calls, brief=brief, fingerprint=DB.fingerprint(brief), contract=contract['fingerprint'],
                    order_applied=order_applied, gate_relocked=relocked, replaced=before)
        if director.language_source is not None:
            crew['language_source'] = director.language_source
        _LOG.info('SITE_CREW brief=%s contract=%s order=%s relocked=%s', crew['fingerprint'], contract['fingerprint'],
                  order_applied, relocked)
        return brief


    @staticmethod
    def _brief_layout(doc: dict, brief) -> dict:
        """The document with the art director's five layout switches (the platform's, whatever the copywriter wrote). Without
        a brief the document is returned as it is."""
        if brief is None:
            return doc
        return {**doc, 'layout': dict(brief['layout'])}

    def _sheet(self, route):
        core = self.core
        images = list(getattr(core, 'uploaded_images', None) or ()) + list(getattr(core, 'generated_images', None) or ())
        sheet = Fx.fact_sheet(route.prompt, asset_plan=getattr(core, 'asset_plan', None), images=images)
        if sheet.problems:
            raise SiteRenderDefect(f'the fact sheet cannot be rendered on this route: {sheet.problems}')
        if sheet.canon_hash != route.canon_hash:
            raise SiteRenderDefect(f'canon {sheet.canon_hash} is not the route\'s {route.canon_hash}')
        return sheet

    def crew_step(self, route, sheet=None, spec=None):
        """The website crew's step, once per build: the art director's brief, applied to the route and the gate. The spec
        architect runs it BEFORE the spec is written (ContentSpecArchitect.create_spec), so the spec's DESIGN-CONTRACT text names
        the contract the page is rendered with; generate() runs it only when nothing did (a generator called on its own).
        A build resumed from its spec checkpoint calls generate(spec) on a fresh worker: the spec carries the brief
        (BRIEF_REQUIREMENT), which is applied again instead of asking the art director a second time. Returns the brief."""
        core = self.core
        if getattr(core, 'site_brief', None) is None:
            sheet = sheet or self._sheet(route)
            offered, _ = K.offered_sections(sheet, route.palette_entry, route.order, route.outline_titles)
            stored = None
            for r in (getattr(spec, 'requirements', None) or ()):
                if r.id == BRIEF_REQUIREMENT:
                    stored = json.loads(r.text.split('\n', 1)[1])
            self._art_direct(route, sheet, offered, restored=stored)
        return core.site_brief

    def generate(self, spec):
        core = self.core
        route = core.site_route
        sheet = self._sheet(route)
        brief = self.crew_step(route, sheet, spec) if self.art_director is not None else None
        offered, skipped = K.offered_sections(sheet, route.palette_entry, route.order, route.outline_titles)
        held = getattr(core, 'design_contract', None)
        if held is not None and held.get('fingerprint') != route.contract_fp:
            raise SiteRenderDefect(f"the G-APPLE gate holds contract {held.get('fingerprint')}, the route rendered "
                                   f"{route.contract_fp}")
        payload = self._payload(route, sheet, offered, brief)
        report = core.site_report
        rounds: list[dict] = []                            # every corrective call of this generation, in order
        report.update(correction_bound=MAX_CORRECTIONS, correction_rounds=rounds)
        doc = self._brief_layout(self.agent.write(payload), brief)
        design = None                                      # the crew's stylesheet by group, written once per build
        # Bounded: a pass that neither breaks nor raises spends one correction, and at most MAX_CORRECTIONS are spent,
        # so the loop body runs at most MAX_CORRECTIONS + 1 times; the `else` below is unreachable and raises.
        for _ in range(MAX_CORRECTIONS + 1):
            problems = V.validate(doc, sheet, offered, route.outline_titles)
            block = V.blocking(problems)
            if any(p.code in INVENTED for p in block):
                # blocking invented facts lose their sentences (strip_invented, free and deterministic) BEFORE any
                # paid correction is spent on them, leaf by leaf. A warn-level finding (the calibrating SITE_CLAIMS
                # gate) is recorded and kept, as before.
                doc, problems = self._without_invented(doc, problems, sheet, offered, route)
                block = V.blocking(problems)
            else:
                self.core.site_report.pop('not_stripped', None)      # nothing of the family is left to report
            if block:
                if len(rounds) >= MAX_CORRECTIONS:
                    report['problems'] = [p.to_dict() for p in problems]
                    raise SiteContentInvalid(f'{len(block)} problem(s) after {MAX_CORRECTIONS} corrections: '
                                             + '; '.join(f'{p.path} {p.code}' for p in block[:6]), problems)
                report.setdefault('corrected', [p.to_dict() for p in block])     # what the first correction was asked
                rounds.append({'round': len(rounds) + 1, 'kind': 'validation', 'call': 'content',
                               'asked': [{'path': p.path, 'code': p.code} for p in block]})
                _LOG.info('SITE_CONTENT_CORRECTION round=%s/%s kind=validation problems=%s', len(rounds),
                          MAX_CORRECTIONS, len(block))
                doc = self._brief_layout(self.agent.correct(payload, doc, block), brief)
                continue
            item_art = getattr(core, 'site_item_art', None)
            if item_art is not None:
                # the owner's account only (site_art.ItemArt): a picture for each step and service, from its real title, once the copy stands;
                # it never raises, and an item without a picture is rendered without one
                item_art(doc, sheet)
            site = self._render_site(doc, sheet, route)
            if self.developer is not None:
                # the website crew: the developer reads the page the platform rendered and writes its design layer (once per
                # build; a copy correction re-renders the same layer); findings on its look go back to it, at most twice
                design = design or self._style(site, sheet, route, brief)
                site, found, design = self._design_rounds(doc, sheet, route, design)
            else:
                found = prepass(core, route, site.html, sheet, site.pages)
            html, lib_skipped = site.html, site.skipped
            blocking = found['block']
            if any(f['owner'] != 'content' for f in blocking):
                report['prepass'] = found
                raise SiteRenderDefect('a check failed outside the model\'s copy before the sandbox: '
                                       + '; '.join(f"{f['acceptance_id']}: {f['message'][:160]}"
                                                   for f in blocking if f['owner'] != 'content')[:1500])
            if not blocking:
                if self.reviewer is not None and design is not None:
                    # the website crew: the finished page is judged against the brief, and returned to the developer for
                    # fixes at most page_reviewer.MAX_RETURNS times (the best page is kept, whatever the reviewer does)
                    site, found, design = self._review_rounds(doc, sheet, route, brief, design, site, found)
                    html, lib_skipped = site.html, site.skipped
                break
            paths, missed = attribute(blocking, doc, sheet)
            if missed:
                report['prepass'] = found
                raise SiteRenderDefect('a copy finding points at no model-written text: '
                                       + '; '.join(f['message'][:160] for f in missed)[:1500])
            if len(rounds) >= MAX_CORRECTIONS:
                report['prepass'] = found
                raise SiteContentInvalid(f'a copy finding remains after {MAX_CORRECTIONS} corrections: '
                                         + '; '.join(f['message'][:160] for f in blocking)[:1500])
            rounds.append({'round': len(rounds) + 1, 'kind': 'copy_check', 'call': 'rewrite',
                           'asked': [{'path': p, 'findings': [m[:300] for m in ms]} for p, ms in sorted(paths.items())]})
            _LOG.info('SITE_CONTENT_CORRECTION round=%s/%s kind=copy_check paths=%s', len(rounds), MAX_CORRECTIONS,
                      len(paths))
            current = dict(V.leaves(doc))
            changes = self.repair_agent.rewrite(doc, {p: current[p] for p in paths},
                                                [m for ms in paths.values() for m in ms], sheet)
            report['prepass_rewrite'] = sorted(changes)
            for path, text in changes.items():
                doc = set_path(doc, path, text)
        else:
            raise RuntimeError(f'the content corrections ran past their bound of {MAX_CORRECTIONS}')
        report['shortened'] = list(doc.get('shortened') or [])
        report['shortened_said'] = [shortened_said(s) for s in report['shortened']]
        if report['shortened']:
            _LOG.warning('SITE_CONTENT_SHORTENED %s', report['shortened'])
        report.update(prepass=found, warnings=[p.to_dict() for p in problems if p.severity == 'warn'],
                      skipped=skipped_report(skipped, lib_skipped, offered, doc),
                      content_calls=self.agent.calls + self.repair_agent.calls,
                      content_sha256=Fx.fingerprint(doc), canon_hash=sheet.canon_hash, page_chars=len(html))
        core.site_sheet = sheet
        bound = R.binds(sheet, route.contract, route.year, _site_kind(route))
        names = [route.outline_titles[k] for k in (route.order or []) if k in route.outline_titles]
        domain = domain_by_slug(route.domain)
        # what the site collects is read from every page: a multi-page site's form is on its contact page
        produced = R.legal_files(doc, sheet, route.contract, ''.join(site.every.values()), domain=domain,
                                 direction=route.direction, year=route.year, outline_titles=route.outline_titles,
                                 order=route.order, script=route.script)
        report['legal'] = LG.summary(domain, produced)             # warehouse 127: the legal page, said in the evidence
        _record_legal(core, produced)
        files = R.repository(doc, sheet, html, spec=spec, contract=route.contract, bound=bound, order_names=names,
                             legal=produced, site=site, design=self._design_state(design))
        check_structure(core, files, site)
        return tuple(FilePatch(path, text) for path, text in sorted(files.items()))

    def _without_invented(self, doc, problems, sheet, offered, route):
        """(document, problems) after strip_invented: the sentences removed are in the evidence ('stripped'), the
        leaves that could not be stripped, and why, in 'not_stripped' (a list per leaf)."""
        def check(d):
            return V.validate(d, sheet, offered, route.outline_titles)
        stripped, removed, left = strip_invented(doc, problems, check, route.outline_titles)
        report = self.core.site_report
        if left:
            report['not_stripped'] = left
        else:
            report.pop('not_stripped', None)
        if not removed:
            return doc, problems
        report.setdefault('stripped', []).extend(removed)
        _LOG.info('SITE_STRIPPED %s', '; '.join(f"{r['path']} {','.join(r['codes'])}" for r in removed))
        return stripped, check(stripped)

    def _render(self, doc, sheet, route, design_css=None):
        return _fluid(route, design_css, lambda css: self._page(doc, sheet, route, css))

    def _page(self, doc, sheet, route, design_css=None):
        return R.render(doc, sheet, route.contract, expect_fp=route.contract_fp, direction=route.direction,
                        year=route.year, outline_titles=route.outline_titles, legal=route.domain is not None,
                        placement=route.placement, hero_art=hero_art_of(route), **_pack(route),
                        order=route.order, windows=route.windows, design_css=design_css)

    def _render_site(self, doc, sheet, route, design_css=None):
        """The site: the one page of _render, or every page of the route's site kind (OMNI_SITE_PAGES=on)."""
        if _site_kind(route) is None:
            return R.Rendered(*self._render(doc, sheet, route, design_css))
        return _render_site(doc, sheet, route, design_css)

    # ---- the website crew's page developer ------------------------------------------------------------------------
    def _design_payload(self, site, sheet, route, brief) -> dict:
        return {'brief': brief, 'pages': site.every, 'spans': sheet.spans(), 'tokens': list(route.contract['tokens'])}

    def _style(self, site, sheet, route, brief) -> dict:
        """The developer's stylesheet by group ({'css': {group: css}}), after one call per group; the evidence says what it
        was asked and what the guard found (site_route.crew.design), also when it is refused (the error propagates: no
        fallback to the library's look)."""
        from . import page_developer as PD
        developer, crew = self.developer, self.core.site_report.setdefault('crew', {})
        evidence = crew['design'] = {'schema': PD.SCHEMA, 'groups': PD.present(site.every),
                                     'bound': {'calls': PD.MAX_CALLS, 'cost_usd': str(developer.max_cost_usd)}}
        try:
            design = developer.style(self._design_payload(site, sheet, route, brief))
        except SiteContentInvalid as exc:
            evidence.update(calls=developer.calls, rounds=developer.rounds, problems=exc.problems,
                            skills_loaded=developer.skill_loads)
            raise
        evidence.update(calls=developer.calls, rounds=developer.rounds, chars=len(PD.assemble(design['css'])),
                        skills_loaded=developer.skill_loads)
        self.core.site_design = design
        return design

    @staticmethod
    def _design_css(design) -> str | None:
        from . import page_developer as PD
        return PD.assemble(design['css']) if design else None

    def _design_state(self, design) -> dict | None:
        """What the repository keeps of the crew's stylesheet (content/design.json), so a repair round, or a build resumed
        after a crash, renders the same layer: None without a developer."""
        if design is None or self.developer is None:
            return None
        brief = getattr(self.core, 'site_brief', None)
        from . import design_brief as DB
        return {'css': design['css'], 'revisions': self.developer.revisions,
                'brief': DB.fingerprint(brief) if brief is not None else None}

    def _design_rounds(self, doc, sheet, route, design):
        """(site, found, design) with the developer's layer on the page and the pre-sandbox gates run on it. A blocking
        finding the crew's route gives the developer (owners.DESIGN_OWNED: contrast, focus, right to left, the design gate)
        goes back to it as edits -- at most page_developer.MAX_REVISIONS rounds in all (the next one raises
        DesignRoundsExhausted) -- and the page is rendered and checked again."""
        from . import page_developer as PD
        core, developer = self.core, self.developer
        while True:
            site = self._render_site(doc, sheet, route, PD.assemble(design['css']))
            found = prepass(core, route, site.html, sheet, site.pages)
            mine = [f for f in found['block'] if f['owner'] == 'design']
            if not mine:
                return site, found, design
            core.site_report['crew']['design'].setdefault('findings', []).append(
                [{'id': f['acceptance_id'], 'message': f['message'][:300]} for f in mine])
            edits = developer.revise(design['css'], mine)
            css, _ = PD.apply_edits(design['css'], edits)
            design = {'css': css}
            core.site_design = design
            core.site_report['crew']['design'].update(calls=developer.calls, rounds=developer.rounds,
                                                      revisions=developer.revisions, chars=len(PD.assemble(css)))

    # ---- the website crew's page reviewer ---------------------------------------------------------------------------
    def _measure(self, site) -> dict:
        """The distinctness record of this page: the metric's own, or {'status': 'NOT_RUN', 'reason'} -- never a pass by
        default (page_reviewer's seam)."""
        from . import page_reviewer as PR
        measure = self.distinctness or PR.measure_distinctness
        try:
            raw = measure(dict(site.every))
        except PR.DistinctnessUnavailable as exc:
            _LOG.warning('SITE_CREW_DISTINCTNESS NOT_RUN %s', exc)
            return {'status': 'NOT_RUN', 'reason': str(exc)[:300]}
        except Exception as exc:                      # a wired metric that crashed: said, never a pass
            _LOG.error('SITE_CREW_DISTINCTNESS crashed %s: %s', type(exc).__name__, exc)
            return {'status': 'NOT_RUN', 'reason': f'{type(exc).__name__}: {exc}'[:300]}
        if not isinstance(raw, dict) or raw.get('status') not in ('pass', 'fail'):
            return {'status': 'NOT_RUN', 'reason': 'the metric returned no pass/fail status'}
        return {'status': raw['status'], 'detail': json.dumps(raw.get('detail'), ensure_ascii=False, default=str)[:1500]}

    def _review_rounds(self, doc, sheet, route, brief, design, site, found):
        """(site, found, design) of the BEST page after the reviewer's looks. Look 1 judges the page the developer finished;
        a `fix` verdict returns it to the developer (PageDeveloper.revise_review: the CSS layer only), the page is rendered and
        the same deterministic gates run on it, and the reviewer looks again. At most page_reviewer.MAX_RETURNS returns. The
        previous best page is kept -- and the reason said in the evidence (crew.review) -- when the reviewer fails (ceiling,
        model error, malformed or contradictory answer), when the developer cannot make a return the CSS guard accepts, when
        a gate now blocks the page, or when the reviewer scores the returned page lower than the one before it."""
        from . import page_developer as PD
        from . import page_reviewer as PR
        core, developer, reviewer = self.core, self.developer, self.reviewer
        ev = core.site_report.setdefault('crew', {})['review'] = {
            'schema': PR.SCHEMA, 'bound': {'returns': PR.MAX_RETURNS, 'calls': PR.MAX_CALLS, 'cost_usd': str(PR.MAX_COST_USD)},
            'screenshots': 'none', 'rounds': [], 'outcome': None}
        groups = PD.present(site.every)
        best = {'design': design, 'site': site, 'found': found, 'verdict': None}
        candidate, outcome = None, None
        for look in range(1, PR.MAX_RETURNS + 2):
            subject = candidate or best
            metric = self._measure(subject['site'])
            entry = {'look': look, 'subject': 'returned' if candidate else 'original', 'distinctness': {k: metric[k] for k in metric if k != 'detail'}}
            ev['rounds'].append(entry)
            try:
                verdict = reviewer.review(PR.build_payload(brief, subject['site'].every, subject['design']['css'], metric, groups),
                                          groups=groups, distinctness=metric)
                entry['skills'] = {'loaded': reviewer.skills_loaded, 'measured': reviewer.measures_recorded}
            except PR.ReviewFailed as exc:
                entry.update(failed=exc.reason, why=str(exc)[:300])
                _LOG.error('SITE_CREW_REVIEW look=%s failed %s', look, exc)
                outcome = 'not_run' if best['verdict'] is None else 'kept_best_review_failed'
                break
            entry.update(verdict=verdict['verdict'], scores=verdict['scores'], total=verdict['total'], fixes=len(verdict['fixes']))
            if candidate is not None:
                if verdict['total'] < best['verdict']['total']:
                    entry['result'] = f"rejected: scored {verdict['total']}, the page before scored {best['verdict']['total']}"
                    outcome = 'kept_best_returned_page_worse'
                    break
                best = {**candidate, 'verdict': verdict}
                entry['result'] = 'accepted'
                candidate = None
            else:
                best['verdict'] = verdict
            if verdict['verdict'] == 'pass':
                outcome = 'passed' if look == 1 else 'passed_after_return'
                break
            if look > PR.MAX_RETURNS:
                outcome = 'rounds_exhausted'
                break
            left = getattr(getattr(reviewer, 'gateway', None), 'time_left', None)       # the build's own clock (BuildControl.time_left)
            if callable(left) and left() < PR.ROUND_SECONDS:
                entry['time_short'] = {'left_s': int(left()), 'round_s': PR.ROUND_SECONDS}
                _LOG.error('SITE_CREW_REVIEW look=%s %ss left, a round needs %ss: the best page ships', look, int(left()), PR.ROUND_SECONDS)
                outcome = 'kept_best_time_short'
                break
            try:
                edits = developer.revise_review(best['design']['css'], verdict['fixes'])
                css, _ = PD.apply_edits(best['design']['css'], edits)
            # TimeoutError and OSError can only come from an unrouted gateway; the routed one wraps every failure in ModelGatewayError
            except (SiteContentInvalid, ModelGatewayError, ModelPolicyViolation, TimeoutError, OSError) as exc:
                # PageDeveloperInvalid, DesignRoundsExhausted, DesignCeiling, or the router failing on the return call (every
                # route refused, the build's call/money bound, a timeout): the page the reviewer already judged ships. A stop or a
                # deadline (BuildCancelled, BuildDeadline) is none of these and keeps propagating.
                entry['return_failed'] = {'type': type(exc).__name__, 'why': str(exc)[:300]}
                _LOG.error('SITE_CREW_REVIEW look=%s the developer could not make the return: %s', look, exc)
                outcome = 'kept_best_return_failed'
                break
            returned = {'css': css}
            page = self._render_site(doc, sheet, route, PD.assemble(css))
            gates = prepass(core, route, page.html, sheet, page.pages)
            entry['returned'] = {'edits': len(edits), 'chars': len(PD.assemble(css)), 'blocking': len(gates['block'])}
            if gates['block']:
                entry['returned']['result'] = 'rejected: ' + '; '.join(f['acceptance_id'] for f in gates['block'][:6])
                outcome = 'kept_best_return_blocked'
                break
            candidate = {'design': returned, 'site': page, 'found': gates}
        core.site_design = best['design']
        ev.update(outcome=outcome, calls=reviewer.calls, returns=developer.review_returns,
                  reviewer_cost_usd=str(reviewer.spent()), developer_calls=developer.calls, developer_rounds=developer.rounds,
                  final=(best['verdict'] or {}).get('total'), reviewed=best['verdict'] is not None)
        if best['verdict'] is not None and best['verdict']['verdict'] != 'pass':
            # the reviewer is still unhappy (rounds used up, a return refused, a failed look): the best page ships and what
            # the reviewer still asked for is in the evidence, said as it was validated (the owner, 2026-12-13); never a build failure
            ev['leftover_findings'] = [{'group': f['group'], 'problem': f['problem'], 'change': f['change']}
                                       for f in best['verdict']['fixes']]
        core.site_report['crew']['design'].update(calls=developer.calls, rounds=developer.rounds, revisions=developer.revisions,
                                                  chars=len(PD.assemble(best['design']['css'])))
        _LOG.info('SITE_CREW_REVIEW outcome=%s looks=%s returns=%s', outcome, len(ev['rounds']), developer.review_returns)
        return best['site'], best['found'], best['design']


# ---- after a failed round -------------------------------------------------------------------------------------------------
def _review_source(core, message: str) -> str:
    from ..behavior_acceptance import find_in_chain
    from ..product_review import ProductReviewExecutor
    review = find_in_chain(getattr(core, 'executor', None), ProductReviewExecutor)
    for r in reversed(getattr(review, 'reviews', None) or []):
        for f in r.get('findings', ()):
            if f"QA review ({f['skill']}): {f['problem']}" == message:
                return f.get('source') or 'unknown'
    return 'unknown'


def classify(core, failure: dict) -> str:
    """The owner of one failure on this route (owners.OWNER; REVIEW per finding). Raises owners.Unowned."""
    aid = str(failure.get('acceptance_id', ''))
    owner = O.owner_of(aid, crew=_developer(core) is not None)
    if owner != O.BY_FINDING:
        return owner
    from ..fact_canon import needs_customer_input
    message = str(failure.get('message', ''))
    listed = bool(needs_customer_input([message], getattr(core.site_route, 'prompt', '')))
    return O.review_owner(message, source=_review_source(core, message), missing_listed=listed)


def expand(core, failures: list[dict]) -> list[dict]:
    """The round's failures in full: the group's summary line (ALSO_FAILING) is replaced by what it summarises."""
    if not any(f.get('acceptance_id') == 'ALSO_FAILING' for f in failures):
        return list(failures)
    group = getattr(getattr(core, 'executor', None), 'group_failures', None) or ()
    own = [f for f in failures if f.get('acceptance_id') != 'ALSO_FAILING']
    seen = {(f.get('acceptance_id'), f.get('message')) for f in own}
    return own + [dict(g.__dict__) for g in group if (g.acceptance_id, g.message) not in seen]


class ContentSiteRepairer:
    """Repair works on content, not code (the proposal's section 7, with the OWNER table)."""

    def __init__(self, core, agent: ContentRepairAgent):
        self.core, self.agent = core, agent
        self.gateway = agent.gateway         # the design critic reviews through the repairer's gateway (design_review)
        self.trace: list[dict] = []

    def repair(self, *, spec, repo_summary, failures):
        core = self.core
        failures = expand(core, [dict(f) for f in failures])
        by_owner: dict[str, list[dict]] = {k: [] for k in O.OWNERS}
        for f in failures:
            try:
                by_owner[classify(core, f)].append(f)
            except O.Unowned as exc:
                self.trace.append({'declined': 'unowned_finding', 'why': str(exc)[:300]})
                raise RepairDeclined('unowned_finding', str(exc)) from exc
        core.site_feedback.extend({'source': 'repair', 'acceptance_id': f.get('acceptance_id'),
                                   'message': str(f.get('message', ''))[:400]} for f in by_owner['advisory'])
        if by_owner['platform']:
            detail = '; '.join(f"{f.get('acceptance_id')}: {str(f.get('message', ''))[:200]}"
                               for f in by_owner['platform'][:6])
            self.trace.append({'declined': 'platform_render_defect', 'failures': detail[:1500]})
            raise RepairDeclined('platform_render_defect', detail)
        if by_owner['customer']:
            from ..fact_canon import needs_customer_input
            core.needs_input = list(needs_customer_input([f.get('message', '') for f in by_owner['customer']],
                                                         core.site_route.prompt) or ())
            raise RepairDeclined('needs_customer_input', '; '.join(str(f.get('message', ''))[:200]
                                                                   for f in by_owner['customer']))
        if not by_owner['content'] and not by_owner['design']:
            raise RepairDeclined('platform_render_defect', 'only advisory findings reached the repairer: the route\'s '
                                                           'advisory filter is not installed')
        # After verified rounds, a refusal never throws the verified work away: every refusal below ends the loop on
        # its best version through RepairDeclined (a model fault -> 'site_content_invalid'; a bind or render fault ->
        # 'platform_render_defect'), with the round's real checks kept. Before the sandbox the generator still raises
        # SiteContentInvalid: nothing has been verified there.
        from ..model_gateway import ModelJSONRejected
        called = self.agent.calls
        developer = _developer(core)
        called_design = developer.calls if developer is not None else 0
        design = None

        def paid() -> bool:
            return self.agent.calls > called or (developer is not None and developer.calls > called_design)
        try:
            repository = repo_summary.get('_repository') or {}
            stored = json.loads(repository[R.SITE_JSON])
            route, sheet = core.site_route, core.site_sheet
            R.check_binds(stored.get('binds') or {}, R.binds(sheet, route.contract, route.year, _site_kind(route)))
            doc = stored['document']
            if developer is not None:
                design = self._stored_design(repository, developer)
            changes: dict = {}
            if by_owner['content']:
                paths, missed = attribute(by_owner['content'], doc, sheet)
                if missed:
                    detail = '; '.join(str(f.get('message', ''))[:200] for f in missed[:6])
                    self.trace.append({'declined': 'platform_render_defect', 'unattributed': detail[:1500]})
                    raise RepairDeclined('platform_render_defect', 'a copy finding points at no model-written text: '
                                         + detail)
                current = dict(V.leaves(doc))
                changes = self.agent.rewrite(doc, {p: current[p] for p in paths},
                                             [m for ms in paths.values() for m in ms], sheet)
                for path, text in changes.items():
                    doc = set_path(doc, path, text)
            if by_owner['design']:
                design = self._revise_design(design, by_owner['design'], developer, doc, sheet, route)
            offered, _ = K.offered_sections(sheet, route.palette_entry, route.order, route.outline_titles)
            problems = V.validate(doc, sheet, offered, route.outline_titles)
            if V.blocking(problems):
                raise SiteContentInvalid('the repair rewrite made the document invalid', problems)
            item_art = getattr(core, 'site_item_art', None)
            if item_art is not None:
                item_art.replace(doc, sheet)          # the owner's item pictures follow their titles into the rewritten copy; a repair asks for no picture
            design_css = self._design_css(design)
            site = (_render_site(doc, sheet, route, design_css) if _site_kind(route) is not None else R.Rendered(*_fluid(route, design_css, lambda design_css: R.render(
                doc, sheet, route.contract, expect_fp=route.contract_fp, direction=route.direction,
                year=route.year, outline_titles=route.outline_titles, order=route.order,
                windows=route.windows, legal=route.domain is not None, placement=route.placement, **_pack(route),
                hero_art=hero_art_of(route), design_css=design_css))))
            html = site.html
            before = getattr(core, 'site_rendered', None)
            # the pages the build was written with: this run's render, or (a build resumed after a crash holds none) the
            # list the repository's own facts file carries
            written = before.files if before is not None else (
                json.loads(repository.get(R.FACTS_JSON) or '{}').get('pages') or [R.SP.HOME_FILE])
            if _site_kind(route) is not None and written != site.files:
                # a copy rewrite sets text only: the site's pages stay the pages the build was written with
                raise SiteRenderDefect(f'the repair changed the site\'s pages from {written} to {site.files}')
            collected = ''.join(site.every.values())      # every page: a multi-page site's form is on its contact page
            # the legal page depends on what the home page collects (a form, a cookie window), not on its copy: a
            # copy repair leaves it as it is (it has also been through the repository transform), and re-writes it
            # only when what the page collects changed or the page is not there
            produced = R.legal_files(doc, sheet, route.contract, collected, domain=domain_by_slug(route.domain),
                                     direction=route.direction, year=route.year, outline_titles=route.outline_titles,
                                     order=route.order, script=route.script)
            try:
                kept = json.loads(repository.get(LG.LEGAL_JSON) or 'null')
            except ValueError:
                kept = None
            if kept is not None and kept.get('collects') == LG.collects(collected) and LG.LEGAL_PAGE in repository:
                produced = {}
            _record_legal(core, produced)
            if site.plan is not None:
                # the structure gate on the repaired site, before a patch is returned: the pages as they will be written
                # over the repository's other files (the legal page and the assets are not touched by a copy repair)
                check_structure(core, {**{p: t for p, t in repository.items() if p not in site.every}, **site.every,
                                       **produced}, site)
        except SiteRenderDefect as exc:
            self.trace.append({'declined': 'platform_render_defect', 'why': str(exc)[:1500]})
            raise RepairDeclined('platform_render_defect', str(exc), paid_call=paid()) from exc
        except SiteContentInvalid as exc:
            ceiling = getattr(exc, 'stop_reason', None)      # the page developer's own ceiling (DesignCeiling): money or calls, never the content
            if ceiling:
                self.trace.append({'declined': ceiling, 'why': str(exc)[:1500]})
                raise RepairDeclined(ceiling, str(exc), paid_call=paid()) from exc
            self.trace.append({'declined': 'site_content_invalid', 'why': str(exc)[:1500], 'problems': exc.problems[:12]})
            raise RepairDeclined('site_content_invalid', str(exc), paid_call=paid()) from exc
        except ModelJSONRejected as exc:                       # a rewrite that is not {"set": {...}} (plain gateway)
            self.trace.append({'declined': 'site_content_invalid', 'why': str(exc)[:1500]})
            raise RepairDeclined('site_content_invalid', str(exc), paid_call=True) from exc
        except (KeyError, ValueError, TypeError) as exc:      # a stored document the platform cannot read back
            self.trace.append({'declined': 'platform_render_defect', 'why': f'{type(exc).__name__}: {exc}'[:1500]})
            raise RepairDeclined('platform_render_defect', f'content/site.json cannot be read back: '
                                 f'{type(exc).__name__}: {exc}', paid_call=paid()) from exc
        self.trace.append({'rewrote': sorted(changes), **({'design_revisions': developer.revisions} if by_owner['design'] else {})})
        core.site_report['repairs'] = core.site_report.get('repairs', 0) + 1
        core.site_report['content_calls'] = core.site_report.get('content_calls', 0) + 1
        crew_files = ((FilePatch(R.DESIGN_JSON, R.design_json(self._design_record(design, developer))),)
                      if design is not None else ())
        return (FilePatch(R.SITE_JSON, R.site_json(doc, stored['binds'])), FilePatch(R.PAGE, html), *crew_files,
                *(FilePatch(path, text) for path, text in sorted({**site.pages, **produced}.items())))

    # ---- the website crew's stylesheet -----------------------------------------------------------------------------
    @staticmethod
    def _design_css(design) -> str | None:
        from . import page_developer as PD
        return PD.assemble(design['css']) if design else None

    def _design_record(self, design, developer) -> dict:
        brief = getattr(self.core, 'site_brief', None)
        from . import design_brief as DB
        return {'css': design['css'], 'revisions': developer.revisions,
                'brief': DB.fingerprint(brief) if brief is not None else None}

    def _stored_design(self, repository, developer) -> dict:
        """The stylesheet the build was written with: this process's (core.site_design), or -- a build resumed after a crash
        holds none -- the repository's own content/design.json, whose spent revisions the developer takes back."""
        held = getattr(self.core, 'site_design', None)
        if isinstance(held, dict) and isinstance(held.get('css'), dict):
            return held
        record = R.read_design(repository.get(R.DESIGN_JSON))
        developer.revisions = max(developer.revisions, int(record.get('revisions') or 0))
        self.core.site_design = {'css': record['css']}
        return self.core.site_design

    def _revise_design(self, design, findings, developer, doc, sheet, route):
        """The stylesheet after the developer's edits for these findings (the look's, owners.DESIGN_OWNED). Needs the page
        the developer reads: the document rendered as the build was written. page_developer raises DesignRoundsExhausted
        after MAX_REVISIONS rounds in all, which ends the loop on its best version (RepairDeclined 'site_content_invalid')."""
        from . import page_developer as PD
        if developer is None or design is None:
            raise RepairDeclined('platform_render_defect', 'a finding on the look reached a build with no page developer')
        site = _render_site(doc, sheet, route, PD.assemble(design['css']))
        payload = {'brief': getattr(self.core, 'site_brief'), 'pages': site.every, 'spans': sheet.spans(),
                   'tokens': list(route.contract['tokens'])}
        edits = developer.revise(design['css'], findings, payload=payload)
        css, _ = PD.apply_edits(design['css'], edits)
        self.core.site_design = {'css': css}
        reviewed = self.core.site_report.get('crew', {}).get('review')
        if isinstance(reviewed, dict) and css != design['css'] and reviewed.get('outcome') != 'not_run':
            # the reviewer judged the CSS BEFORE this repair; no new look is paid for, so the evidence says the verdict is stale
            # and never reports `passed` for a stylesheet nobody reviewed
            reviewed.setdefault('reviewed_outcome', reviewed.get('outcome'))
            reviewed['outcome'] = 'stale_after_repair'
            reviewed['review_stale_after_repair'] = True
        crew = self.core.site_report.setdefault('crew', {}).setdefault('design', {})
        crew.update(calls=developer.calls, rounds=developer.rounds, revisions=developer.revisions,
                    chars=len(PD.assemble(css)))
        return self.core.site_design


# ---- route-level executors --------------------------------------------------------------------------------------------------
class ThresholdRecorder:
    """Keeps the verification group's threshold report (the sandbox build and the fixed tests): when the advisory filter
    turns a round whose only failures were advisory into a pass, the pass carries the threshold's own test count --
    the group's failure report has none (release_policy would read the tests as UNKNOWN)."""

    def __init__(self, inner):
        self._inner = inner
        self.last = None

    def __getattr__(self, item):
        if item in ('_inner', 'last'):
            raise AttributeError(item)
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        self.last = self._inner.execute(repository=repository, spec=spec)
        return self.last


class AdvisoryFilterExecutor:
    """Takes advisory failures (the OWNER table) out of a round and records them as library feedback. Installed
    INSIDE the quality gate, around the verification group (site_content.install): a round it turns into a pass still
    meets the in-loop quality assessment, and carries the threshold's test count. Every round it also reconciles the
    QA review's record with the route's ownership: the model reviewer's blocking findings are counted as 'advisory',
    not 'blocking', so the release policy does not fail a build on what the route records as library feedback."""

    def __init__(self, inner, core, recorder: ThresholdRecorder | None = None):
        self._inner, self._core, self._recorder = inner, core, recorder

    def __getattr__(self, item):
        if item in ('_inner', '_core', '_recorder'):
            raise AttributeError(item)
        return getattr(self._inner, item)

    def _reconcile_review(self, *, record: bool) -> None:
        from ..behavior_acceptance import find_in_chain
        from ..product_review import ProductReviewExecutor
        review = find_in_chain(self._inner, ProductReviewExecutor)
        last = (getattr(review, 'reviews', None) or [None])[-1]
        if not isinstance(last, dict) or last.get('route_reconciled'):
            return
        moved = []
        for f in last.get('findings') or ():
            if f.get('severity') != 'blocking' or f.get('source') != 'reviewer':
                continue
            message = f"QA review ({f.get('skill')}): {f.get('problem')}"
            if O.review_owner(message, source='reviewer', missing_listed=False) == 'advisory':
                f['route_owner'] = 'advisory'
                moved.append(message)
        last['route_reconciled'] = True
        if moved:
            last['blocking'] = max(0, int(last.get('blocking') or 0) - len(moved))
            last['advisory'] = len(moved)
            if record:
                self._core.site_feedback.extend({'source': 'review', 'acceptance_id': 'REVIEW', 'message': m[:400]}
                                                for m in moved)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        self._reconcile_review(record=report.passed)
        if report.passed:
            return report
        failures = expand(self._core, [dict(f.__dict__) for f in report.failures])
        keep, advisory = [], []
        for f in failures:
            try:
                owner = classify(self._core, f)
            except O.Unowned:
                owner = 'unowned'                       # kept: the repairer stops on it loudly
            (advisory if owner == 'advisory' else keep).append(f)
        if not advisory:
            return report
        self._core.site_feedback.extend({'source': 'round', 'acceptance_id': f.get('acceptance_id'),
                                         'message': str(f.get('message', ''))[:400]} for f in advisory)
        _LOG.info('SITE_ADVISORY recorded=%d kept=%d', len(advisory), len(keep))
        if not keep:
            base = getattr(self._recorder, 'last', None)
            tests = base.tests_executed if base is not None and base.passed else report.tests_executed
            return ExecutionReport(True, (), report.build_log, tests_executed=tests)
        return replace(report, failures=tuple(AcceptanceFailure(f['acceptance_id'], f.get('message', ''),
                                                                f.get('evidence', '') or '') for f in keep))


class SiteParityExecutor:
    """The served page is the rendered page (as far as the preview reads it) and the only page of the repository."""

    GATE = 'SITE_PARITY'

    def __init__(self, inner, core, mode: str):
        self._inner, self._core, self.mode = inner, core, mode
        self.last_parity = None

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def execute(self, *, repository, spec):
        report = self._inner.execute(repository=repository, spec=spec)
        legal = LG.findings(repository, domain_by_slug(getattr(getattr(self._core, 'site_route', None), 'domain', None)),
                            written=getattr(self._core, 'site_legal_written', None))
        if not report.passed and legal:             # the legal check reads the repository only: no earlier stage hides it
            self._core.site_report['legal_findings'] = legal
            return replace(report, failures=tuple(report.failures) + tuple(AcceptanceFailure('gate-SITE_LEGAL', f) for f in legal))
        # the structure gate, every round, on the repository the round verified (a multi-page site only): like the legal
        # page it is not a mode -- a site whose page, menu link or anchor is missing is not delivered
        rendered = getattr(self._core, 'site_rendered', None)
        structure = R.structure(repository, rendered, transformed=True) if rendered is not None else None
        if structure is not None:
            self._core.site_report.setdefault('site', {})['structure_last_round'] = structure
            if structure['findings']:
                failures = tuple(AcceptanceFailure(STRUCTURE_ID, f) for f in structure['findings'][:12])
                return ExecutionReport(False, tuple(report.failures) + failures, report.build_log)
        if not report.passed:
            return report
        from ..behavior_acceptance import find_in_chain
        from ..preview_smoke import PreviewReadyExecutor
        preview = find_in_chain(self._inner, PreviewReadyExecutor)
        pages = getattr(preview, 'last_pages', None) if preview is not None else None
        findings = []
        planned = set(rendered.every) if rendered is not None else {R.PAGE}       # a multi-page site's own pages
        if rendered is None and getattr(getattr(self._core, 'site_route', None), 'site_kind', None) is not None:
            # a build resumed after a crash holds no render yet: the pages are the ones its facts file lists (the
            # structure gate runs again from the first repair, which renders the site)
            try:
                listed = json.loads(repository.get(R.FACTS_JSON) or '{}').get('pages') or []
            except ValueError:
                listed = []
            planned |= {R.SP.PUBLIC + f for f in listed if isinstance(f, str)}
        others = sorted(p for p in repository if p.lower().endswith(('.html', '.htm')) and p not in planned
                        and p != LG.LEGAL_PAGE)
        if others:
            findings.append(f'other HTML documents in the repository: {others}')
        if not isinstance(pages, dict) or not isinstance(pages.get('/'), str):
            self.last_parity = {'status': 'NOT_RUN', 'mode': self.mode, 'reason': 'no served page from the preview',
                                'findings': findings}
        else:
            # both sides as the preview returns them: a long page up to its last complete section (served_cut)
            page = str(repository.get(R.PAGE, ''))
            if served_cut(pages['/'], full_length=len(page)) != served_cut(page):
                findings.append('the served GET / is not the rendered public/index.html')
            self.last_parity = {'status': 'fail' if findings else 'pass', 'mode': self.mode, 'findings': findings}
        self._core.site_report['parity'] = self.last_parity
        if legal:                                   # the legal page is not a mode: a business with a domain has one
            self._core.site_report['legal_findings'] = legal
            return ExecutionReport(False, tuple(AcceptanceFailure('gate-SITE_LEGAL', f) for f in legal), report.build_log)
        if findings and self.mode == 'block':
            return ExecutionReport(False, tuple(AcceptanceFailure('gate-SITE_PARITY', f) for f in findings),
                                   report.build_log)
        whole = self._whole_page_review(repository)
        if whole:
            return replace(report, passed=False, failures=tuple(report.failures) + whole)
        return report

    def _whole_page_review(self, repository) -> tuple:
        """Review S7 (2026-11-26): the review stage reads a long page up to its last complete section (served_cut),
        and a repair round may rewrite copy past it. Every round, a page longer than the preview's capture is read
        whole by the same truth gate the pre-pass runs, and a blocking finding fails the round as the review's own
        would -- so the copy checked is never less than on main, where the raw 45,000 characters were read."""
        from ..preview_smoke import SERVED_CUT
        route = getattr(self._core, 'site_route', None)
        page = str(repository.get(R.PAGE, ''))
        # a multi-page site: the review stage reads the served home page only, so every other page is read here, whole
        rendered = getattr(self._core, 'site_rendered', None)
        inner = {p: str(repository[p]) for p in (rendered.pages if rendered is not None else ()) if p in repository}
        read = {**({R.PAGE: page} if len(page) >= SERVED_CUT else {}), **inner}
        if route is None or not read:
            return ()
        from ..fact_canon import build_canon
        from ..skills_runtime import _invented_contact
        out = tuple(AcceptanceFailure('REVIEW', f'QA review ({f.skill}): {f.problem}', 'truth gate on the whole page')
                    for f in _invented_contact(read, {'request': route.prompt, 'canon': build_canon(route.prompt)})
                    if f.severity == 'blocking')
        self._core.site_report['whole_page_review'] = {'chars': len(page), 'blocking': [f.message for f in out],
                                                       **({'pages': sorted(read)} if inner else {})}
        return out
