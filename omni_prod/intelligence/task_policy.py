"""Task classes and model eligibility (Wave A §2, §5.3, §6.3, §11).

Before Wave A only codegen/repair/modification/review had a quality floor;
every other task (including `architecture`) defaulted to floor 0, so with
cost-first routing the cheapest model won the architecture call. Every task
class is now explicit:

  preferred_floor   models at or above it are tried first (cheapest first)
  mandatory_floor   models below it are NEVER used for this task, not even as
                    escalation: the call fails instead of silently degrading
  allow_models      optional allow-list (model ids), e.g. intake conversation
  deny_models       model ids NEVER used for this task, whatever their price or quality (evidence-based)
  require_independent_of   tasks whose authoring models must not review

Unknown task names get the strictest generic policy ('general'), never 0.
OMNI_MODEL_TASK_MIN_QUALITY (JSON) still overrides preferred floors (ops knob);
mandatory floors are not overridable by environment. The explicit LIGHT
codegen policy (70 instead of 85) requires the bound build cost class.
"""
from __future__ import annotations

from dataclasses import dataclass, replace


@dataclass(frozen=True)
class TaskClass:
    key: str
    description: str
    preferred_floor: int
    mandatory_floor: int
    allow_models: tuple[str, ...] = ()
    deny_models: tuple[str, ...] = ()
    require_independent_of: tuple[str, ...] = ()
    deterministic_first: bool = False   # a parser/validator answers it when possible
    # CEO 2026-11-08 (docs/PIPELINE_DECISIONS_2026-11-08_HE.md): the station's model, in order, among the models
    # that meet the floor and the reviewer rule; the rest stay as fallback (cheapest first). Catalog endpoint names.
    prefer_models: tuple[str, ...] = ()

    def __post_init__(self):
        if not 0 <= self.mandatory_floor <= self.preferred_floor <= 100:
            raise ValueError(f'{self.key}: floors must satisfy 0 <= mandatory <= preferred <= 100')


CODE_WRITING_DENY = ('gpt-6-luna',)
CODE_STATION = ('anthropic-claude-sonnet-5-5', 'gemini-3-8-flash')
QA_STATION = ('openai-gpt-6-1-sol', 'gemini-3-8-flash')
CONVERSATION_STATION = ('anthropic-claude-sonnet-5-5',)
ARCHITECT_STATION = ('anthropic-claude-sonnet-5-5', 'openai-gpt-6-1-sol')

TASK_CLASSES: dict[str, TaskClass] = {t.key: t for t in (
    TaskClass('general', 'unclassified call (strict default)', 70, 70),
    TaskClass('classification', 'route a change request / intent', 70, 70),
    # The owner, 2026-11-17 (DECISIONS 10, "you decide everything"): the first conversation is a live agent that
    # knows the work, and what is said there decides what gets built -- the strong model first (preferred 85, the
    # conversation station Sonnet), the mandatory floor unchanged: an unavailable strong model degrades to the
    # standard lane, never below 70.
    TaskClass('conversation', 'customer intake dialogue (Hebrew/English)', 85, 70, prefer_models=CONVERSATION_STATION),
    # Master directive stage 1: HIGH/RISKY intake turns escalate to the strongest
    # allowed model first (preferred 85); the mandatory floor stays 70, so an
    # unavailable strong model degrades to the standard lane, never below it.
    TaskClass('conversation_complex', 'complex or sensitive intake turn (escalated)', 85, 70,
              prefer_models=CONVERSATION_STATION),
    TaskClass('intake_extraction', 'structured requirements from the dialogue', 70, 70, deterministic_first=True),
    TaskClass('architecture', 'architecture + plan for the build', 85, 70, prefer_models=ARCHITECT_STATION),
    # Founder 2026-10-20: gpt-6-luna out of code writing. Paid run 39377332673 (inspect 39378559811): every
    # codegen/repair answer of it (4 of 4, 22-38k characters) was invalid JSON and was thrown away; the cost-first
    # router picked it only because it is the cheapest model the light class admits. Small calls (architecture,
    # review, a narrow pre-flight fix) answered correctly 6 of 6 and stay allowed.
    # Codegen defaults to 85. The explicit LIGHT exception is applied by task_class using the bound build class.
    TaskClass('codegen', 'write the product code', 85, 85, deny_models=CODE_WRITING_DENY, prefer_models=CODE_STATION),
    TaskClass('repair', 'fix failing checks', 85, 70, deny_models=CODE_WRITING_DENY, prefer_models=CODE_STATION),
    TaskClass('modification', 'change an existing product', 85, 70, deny_models=CODE_WRITING_DENY,
              prefer_models=CODE_STATION),
    TaskClass('review', 'QA review of generated code', 85, 70, require_independent_of=('codegen', 'repair', 'modification'),
              prefer_models=QA_STATION),
    # A7 owner directive #523: the staged visual critic uses the measured Gemini vision route.
    # No unapproved provider fallback. A6 text QA keeps its existing review task and policy.
    TaskClass('visual_review', 'A7 review of actual product screenshots', 85, 85,
              allow_models=('gemini-3.8-flash',), prefer_models=('gemini-3-8-flash',),
              require_independent_of=('codegen', 'repair', 'modification')),
    TaskClass('security_review', 'security review', 85, 85, require_independent_of=('codegen', 'repair', 'modification'),
              prefer_models=QA_STATION),
)}

# The floors that existed before Wave A (codegen/repair/modification/review
# 85, preferred) are unchanged; the mandatory 70 equals the catalog minimum
# quality the worker already enforced (OMNI_MODEL_MIN_QUALITY=70), so builds
# keep exactly their verified routing while escalation stays explicit.

# The tasks whose require_independent_of the router ENFORCES (routed_gateway: every route that served one of those
# tasks in this build is dropped; none left = NoIndependentModel). #526 review finding 2: the Gemini critic could grade a
# site Gemini wrote (codegen's second station model). 'review' keeps it as a soft sort key (ranked_routes) until the
# owner decides; 'security_review' declares it and is not enforced either.
ENFORCED_INDEPENDENCE = frozenset({'visual_review'})


def task_class(task: str | None, *, cost_class=None) -> TaskClass:
    tc = TASK_CLASSES.get(task or 'general', TASK_CLASSES['general'])
    # Founder 2026-10-22: LIGHT uses its available model for codegen; other classes retain 85.
    if tc.key == 'codegen' and getattr(cost_class, 'value', cost_class) == 'light':
        return replace(tc, preferred_floor=70, mandatory_floor=70)
    return tc


def eligible(task: str, *, model_id: str, quality: int, cost_class=None) -> bool:
    tc = task_class(task, cost_class=cost_class)
    if quality < tc.mandatory_floor or model_id in tc.deny_models:
        return False
    return not tc.allow_models or model_id in tc.allow_models


def describe() -> list[dict]:
    return [{'task': t.key, 'description': t.description, 'preferred_floor': t.preferred_floor,
             'mandatory_floor': t.mandatory_floor, 'allow_models': list(t.allow_models), 'deny_models': list(t.deny_models),
             'independent_of': list(t.require_independent_of), 'deterministic_first': t.deterministic_first,
             'prefer_models': list(t.prefer_models)}
            for t in TASK_CLASSES.values()]
