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
# The owner, 2026-11-29 (warehouse 124): "the most professional for this job; you choose". A vision station: the two models that have
# production evidence of reading screenshots (vision_models.VISION_MODELS: gpt-6.1-sol 20 design reviews, gemini-3.8-flash 4).
# Not the conversation station's model (shot_fix rule 6) and not Opus 5.5 (no vision evidence, not on that list).
VISION_FIX_STATION = ('openai-gpt-6-1-sol', 'gemini-3-8-flash')
# The owner, 2026-12-21 ("מאשר אפשרות א": a picture reviewer that runs in his account only, on Google's cheap flash model, a cap of 0.30 USD a
# build, findings as information only): the playtest's three pictures of a free-form game (game_free/playtest_review.py). The one model he approved,
# named by its catalog endpoint AND its provider id (as VISION_FIX_DENY, `eligible` compares both): any other model is never called for this task,
# so the cost cap rests on a price that is known (intelligence/prices.py: gemini-3.8-flash). A model that is not on vision_models.VISION_MODELS is
# refused by the gateway in any case.
GAME_PLAYTEST_MODELS = ('gemini-3-8-flash', 'gemini-3.8-flash')
GAME_PLAYTEST_TASK = 'game_playtest'
# Tasks whose cost is a fixed cap of the call site (the owner's 0.30 USD of the picture review): ONE request is ONE call. The gateway never continues a cut answer of them
# (continuation_bound 0, 2026-12-22 review of #900: a cut answer cost up to 8 more requests), never repeats a transient failure and never tries a second route.
SINGLE_REQUEST_TASKS = frozenset({GAME_PLAYTEST_TASK})
# shot_fix rule 6, enforced and not left to preference (the owner, 2026-11-29): the conversation station's model is never called for
# a screenshot fix. `eligible` compares the provider model id; the endpoint name is listed too, so a catalog that names it either way holds.
VISION_FIX_DENY = ('claude-sonnet-5-5', 'anthropic-claude-sonnet-5-5')
ARCHITECT_STATION = ('anthropic-claude-sonnet-5-5', 'openai-gpt-6-1-sol')
# The owner, 2026-12-07: the stage that plans the whole build and directs the others runs on a strong model for EVERY customer:
# Claude Opus 5.5 first, then the station above (Sonnet) when Opus is not available or fails. Opus is a `stage_only` catalog entry
# (unmeasured, disabled for every ordinary route); the gateway's strong lead is the one ordinary path that may call it: for the
# architecture of every build, and for the codegen of a build whose plan says `complex` (below). `eligible` keeps it out of
# every other task, also on the day the owner enables the entry (the lead bypasses `eligible` for that one codegen case). Fable 5.2 (2x the price of Opus, no quality evidence
# in the repository that it is the stronger one) is not in this chain; the owner's own stage plan still names it.
ARCHITECT_LEAD_TASK = 'architecture'
ARCHITECT_LEAD_MODEL = 'anthropic-claude-opus-5-5'            # the catalog endpoint name
ARCHITECT_ONLY_MODELS = (ARCHITECT_LEAD_MODEL, 'claude-opus-5-5')   # endpoint name and provider model id, as VISION_FIX_DENY
ARCHITECT_MODES = ('strong', 'station')
# The owner, 2026-12-07 (second order): route by difficulty. The difficulty signal is the one the intake contract already
# computes for every build (intake.contract.from_brief: weight of the requirements, integrations, sign-in and personal data;
# a family that is not a web app or website, a game for one, is `complex` outright) and the plan stores (planning.architect
# `plan['complexity']`, bound to the build at admission). There is no second classifier here, only the three values it can say.
BUILD_COMPLEXITIES = ('simple', 'standard', 'complex')
HARD_COMPLEXITY = 'complex'
HARD_CODEGEN_TASK = 'codegen'


def build_complexity(value) -> str | None:
    """The complexity the plan bound to a build says, validated: None when the build has none (a build admitted before the plan
    carried it: it routes as an ordinary build), one of BUILD_COMPLEXITIES otherwise. Any other value raises: it is never read as
    simple or as complex."""
    if value is None:
        return None
    if value not in BUILD_COMPLEXITIES:
        raise ValueError(f'build complexity must be one of {list(BUILD_COMPLEXITIES)} or absent, not {value!r}')
    return value


HARD_CODEGEN_MODES = ('strong', 'station')


def hard_codegen_mode() -> str:
    """OMNI_HARD_CODEGEN_MODEL: `strong` (default, the owner's order of 2026-12-07: a `complex` build's code is written by the
    strong model) or `station` (the kill switch: codegen routes as before). Any other value raises."""
    import os
    mode = (os.getenv('OMNI_HARD_CODEGEN_MODEL') or 'strong').strip().lower()
    if mode not in HARD_CODEGEN_MODES:
        raise ValueError(f'OMNI_HARD_CODEGEN_MODEL must be one of {list(HARD_CODEGEN_MODES)}, not {mode!r}')
    return mode


def architect_mode() -> str:
    """OMNI_ARCHITECT_MODEL: `strong` (default, the owner's decision of 2026-12-07: Opus leads the architecture) or `station`
    (the kill switch: the architecture stage routes as before, by ARCHITECT_STATION). Any other value raises; it is never read
    as one of the two."""
    import os
    mode = (os.getenv('OMNI_ARCHITECT_MODEL') or 'strong').strip().lower()
    if mode not in ARCHITECT_MODES:
        raise ValueError(f'OMNI_ARCHITECT_MODEL must be one of {list(ARCHITECT_MODES)}, not {mode!r}')
    return mode


QUALITY_ROUTING_MODES = ('off', 'on')


def quality_routing_mode() -> str:
    """OMNI_QUALITY_ROUTING: `off` (default: nothing changes) or `on` (E04, docs/design/quality-routing.md: a repair round goes first
    to an approved model stronger than the one whose work failed the check or came back from the reviewer). The owner decides
    whether to turn it on. Any other value raises; it is never read as one of the two."""
    import os
    mode = (os.getenv('OMNI_QUALITY_ROUTING') or 'off').strip().lower()
    if mode not in QUALITY_ROUTING_MODES:
        raise ValueError(f'OMNI_QUALITY_ROUTING must be one of {list(QUALITY_ROUTING_MODES)}, not {mode!r}')
    return mode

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
    # S6.3 (the owner, 2026-11-26): the words of a direction sketch -- one small call, the conversation's floors and station
    TaskClass('direction_sketch', 'the headline and first words of a direction sketch', 85, 70,
              prefer_models=CONVERSATION_STATION),
    # warehouse 124 (the owner, 2026-11-21): the screenshot a customer takes of their build, read by a vision model that answers
    # with exact edit blocks. A focused candidate of its own: never the conversation agent's model (rule 6), and only a model
    # with evidence that it reads images is ever called (vision_models; the quote and the gateway both refuse the rest).
    TaskClass('screenshot_fix', 'the exact component a customer\'s screenshot points at, as edit blocks', 85, 70,
              deny_models=VISION_FIX_DENY, prefer_models=VISION_FIX_STATION),
    # The owner, 2026-12-17 (docs/design/model_led_phase2_2026-12-17.md section 9): the picture he uploads to the conversation is read ONCE,
    # in his account only, into a generic description (what is in it, style, colours, layout; no protected names). The same vision
    # station and the same refusal of the conversation agent's model as the screenshot fix: an existing station, no new provider.
    TaskClass('image_reading', 'a generic description of a picture the owner uploads to the conversation', 85, 70,
              prefer_models=VISION_FIX_STATION, deny_models=VISION_FIX_DENY),
    TaskClass(GAME_PLAYTEST_TASK, 'a look at the three pictures of a free-form game\'s playtest (information only, the owner\'s account)', 85, 70,
              allow_models=GAME_PLAYTEST_MODELS, prefer_models=GAME_PLAYTEST_MODELS[:1]),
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
    TaskClass('security_review', 'security review', 85, 85, require_independent_of=('codegen', 'repair', 'modification'),
              prefer_models=QA_STATION),
)}

# The floors that existed before Wave A (codegen/repair/modification/review
# 85, preferred) are unchanged; the mandatory 70 equals the catalog minimum
# quality the worker already enforced (OMNI_MODEL_MIN_QUALITY=70), so builds
# keep exactly their verified routing while escalation stays explicit.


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
    if model_id in ARCHITECT_ONLY_MODELS and tc.key != ARCHITECT_LEAD_TASK:   # Opus serves the architecture alone (2026-12-07)
        return False
    return not tc.allow_models or model_id in tc.allow_models


def describe() -> list[dict]:
    return [{'task': t.key, 'description': t.description, 'preferred_floor': t.preferred_floor,
             'mandatory_floor': t.mandatory_floor, 'allow_models': list(t.allow_models), 'deny_models': list(t.deny_models),
             'independent_of': list(t.require_independent_of), 'deterministic_first': t.deterministic_first,
             'prefer_models': list(t.prefer_models)}
            for t in TASK_CLASSES.values()]
