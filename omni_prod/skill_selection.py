"""Which quality skills a build's agents are told about: chosen by the product kind and the stage, with no model call.

Before this module every architect, generator and repair prompt carried every runtime skill of its role
(`skills_runtime.guidance_for`, composed once at import time), whatever was being built. Now the prompt of one build is
composed from the skills that apply to the product kind the platform ALREADY decided:

  content_site  the approved brief block records a CONTENT-ONLY website (`product_architect.content_only_approved`, or
                the "site-content" requirement of the spec that brief produced)
  web           an approved brief block exists and says neither a game nor a content-only site: a website or an app
                (the prompt does not say which, so nothing that separates the two is dropped)
  game          the approved brief's output type line says a game (`intake.families.read_output_type`)
  unknown       no approved brief block, or nothing readable: EVERY skill of the role is loaded exactly as before, and
                the record says so (a warning in the log and `fallback: true` in the evidence). Never silent.

This reads decisions the intent mechanism already wrote. It does not classify, parse or change that mechanism.

A skill is left out only where the repository itself says it does not apply to the kind, and the reason is written next
to the entry in `NOT_FOR` (the skill's own `boundaries`, or the platform's own CONTENT_ONLY_RULES). Nothing is left out
because of the stage: the roles already differ by stage (the architect loads 6 skills, the generator 17), and a repair
round needs the same rules the review judges it by. `tests/test_skill_selection.py` holds the other direction: for every
kind and role, every skill that the repository declares as required for that kind is still in the prompt.

The static probes and the review checklist (`skills_runtime.static_findings`, `checklist_for_review`) are not touched:
review judges every build against every probe, whichever skills the writing prompts carried.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from . import skills_runtime as SR

log = logging.getLogger(__name__)

KIND_CONTENT_SITE, KIND_WEB, KIND_GAME, KIND_UNKNOWN = 'content_site', 'web', 'game', 'unknown'
KINDS = (KIND_CONTENT_SITE, KIND_WEB, KIND_GAME, KIND_UNKNOWN)

STAGE_OF_ROLE = {SR.ROLE_ARCHITECT: 'plan', SR.ROLE_GENERATOR: 'write', SR.ROLE_REPAIR: 'repair',
                 SR.ROLE_EVOLUTION: 'change', SR.ROLE_REVIEWER: 'review'}

_CONTENT_RULES = ('autonomous_agents.CONTENT_ONLY_RULES tells every model role: "Do NOT add a database, login, forms that '
                  'store anything, /api/* record endpoints"')

# Skills whose NOT_FOR entry holds only while nothing in the build mentions a game: a kindergarten's site with a memory
# game inside is a website that needs the game skill (review of #818, finding 3).
UNLESS_GAME_MENTIONED = frozenset({'skill.game_2d'})
_GAME_WORDS = re.compile(r'game|משחק', re.I)

# skill key -> {kind: why the skill does not apply to that kind}. The ONLY place a skill is left out of a prompt.
NOT_FOR: dict[str, dict[str, str]] = {
    'skill.game_2d': {
        KIND_CONTENT_SITE: 'its own boundaries: "ONLY when the request is a game; every other product ignores this skill", and nothing in the build mentions a game',
        KIND_WEB: 'its own boundaries: "ONLY when the request is a game; every other product ignores this skill", and nothing in the build mentions a game',
    },
    'skill.landing_conversion': {
        KIND_GAME: 'its own boundaries: "ONLY content/marketing sites and landing pages"',
    },
    'skill.data_model': {KIND_CONTENT_SITE: 'a content-only site has no storage schema; ' + _CONTENT_RULES},
    'skill.data_integrity': {KIND_CONTENT_SITE: 'a content-only site has no server-side records to protect; ' + _CONTENT_RULES},
    'skill.api_design': {KIND_CONTENT_SITE: 'a content-only site has no record API; ' + _CONTENT_RULES},
}


# Stage B (designed, switched off: feature_flags.skill_focus_on). A repair round whose failures are ALL review findings of
# named skills ("QA review (skill.x): ...", product_review.REVIEW_FAILURE_ID) is told the guidance of those skills plus a
# fixed core; anything else in the round (a failed test, a compile error, a gate, an unnamed or unknown skill) keeps every
# skill of the role. A skill a failure names is ALWAYS loaded, even where NOT_FOR would leave it out for the kind.
FOCUS_CORE = ('skill.request_fidelity', 'skill.repair_method', 'skill.security_basics')
_REVIEW_FAILURE = re.compile(r'^QA review \((skill\.[a-z0-9_]+)\):')


def failed_skills(failures) -> tuple[frozenset, bool]:
    """(skills the failures name, True when EVERY failure names a skill of the repair role). A round with no failures, or
    with one failure that is not a review finding of such a skill, is not focusable."""
    known = {s.key for s in SR.skills_for(SR.ROLE_REPAIR)}      # a finding of a skill that is not told to the repair role (spec_precision: architect and reviewer only) cannot be focused: it names nothing to load
    named, every = set(), bool(failures)
    for failure in failures or ():
        match = _REVIEW_FAILURE.match(str((failure or {}).get('message', '')) if isinstance(failure, dict) else '')
        if match and match.group(1) in known:
            named.add(match.group(1))
        else:
            every = False
    return frozenset(named), every


def kind_from_prompt(prompt: str) -> tuple[str, str]:
    """(kind, basis) of an approved build prompt. Reads only what discovery wrote into the approved-brief block."""
    from .intake.families import read_output_type
    from .persistence import _MARKER
    from .product_architect import content_only_approved
    flat = ' '.join((prompt or '').split())
    if not _MARKER.search(flat):
        return KIND_UNKNOWN, 'the prompt has no approved-brief block'
    if read_output_type(prompt) == 'game':
        return KIND_GAME, 'the approved brief says output type game'
    if content_only_approved(prompt):
        return KIND_CONTENT_SITE, 'the approved brief records a CONTENT-ONLY website with no sign-in and no personal data'
    return KIND_WEB, 'an approved brief with no game line and no content-only record: a website or an app'


def kind_from_spec(spec) -> tuple[str, str]:
    """A spec says content_site only through the requirement the CONTENT-ONLY floor writes; anything else is not known."""
    for req in getattr(spec, 'requirements', ()) or ():
        if getattr(req, 'id', '') == 'site-content' and str(getattr(req, 'text', '')).startswith('CONTENT-ONLY website'):
            return KIND_CONTENT_SITE, 'the spec carries the CONTENT-ONLY "site-content" requirement'
    return KIND_UNKNOWN, 'the spec does not say what kind of product it is'


@dataclass(frozen=True)
class Selection:
    role: str
    stage: str
    kind: str
    loaded: tuple[str, ...]
    skipped: tuple[tuple[str, str], ...]            # (skill key, reason)
    chars_all: int                                  # guidance characters of every skill of the role (the old prompt)
    chars_loaded: int
    focus: tuple[str, ...] = ()                     # the skills the failures of this round named (stage B); () = no focus

    @property
    def fallback(self) -> bool:
        return self.kind == KIND_UNKNOWN

    def to_dict(self) -> dict:
        return {'role': self.role, 'stage': self.stage, 'kind': self.kind, 'fallback': self.fallback,
                'loaded': list(self.loaded), 'skipped': [{'skill': k, 'reason': r} for k, r in self.skipped],
                'guidance_chars_all': self.chars_all, 'guidance_chars_loaded': self.chars_loaded,
                **({'focus': list(self.focus)} if self.focus else {})}      # the record is exactly main's unless a round was focused


def select(role: str, kind: str, mentions_game: bool = False, focus: frozenset | None = None) -> Selection:
    """`focus` (stage B): the skills the failures of this repair round name, or None. Only the repair role is ever
    focused, and only with a non-empty set: the caller (SkillContext.system) passes it when the flag is on and every
    failure of the round names a skill."""
    if kind not in KINDS:
        raise ValueError(f'unknown product kind {kind!r}; one of {KINDS}')
    every = SR.skills_for(role)
    focused = bool(focus) and role == SR.ROLE_REPAIR
    loaded, skipped = [], []
    for skill in every:
        why = NOT_FOR.get(skill.key, {}).get(kind)
        if why and mentions_game and skill.key in UNLESS_GAME_MENTIONED:
            why = None
        if focused:
            if skill.key in focus:
                why = None                                   # a failure names it: it is told, whatever the kind
            elif not why and skill.key not in FOCUS_CORE:
                why = 'stage B focus: this repair round\'s failures name other skills'
        (skipped if why else loaded).append((skill, why))
    return Selection(role=role, stage=STAGE_OF_ROLE.get(role, role), kind=kind,
                     loaded=tuple(s.key for s, _ in loaded), skipped=tuple((s.key, w) for s, w in skipped),
                     chars_all=sum(len(s.guidance) for s in every), chars_loaded=sum(len(s.guidance) for s, _ in loaded),
                     focus=tuple(sorted(focus)) if focused else ())


def guidance_text(role: str, selection: Selection) -> str:
    """The same text `skills_runtime.guidance_for(role)` writes, over the selected skills only."""
    chosen = [s for s in SR.skills_for(role) if s.key in selection.loaded]
    if not chosen:
        return ''
    return ' Product quality skills (' + ', '.join(f'{s.key}@{s.version}' for s in chosen) + '): ' + \
        ' '.join(s.guidance for s in chosen)


def _spec_text(spec) -> str:
    parts = [getattr(spec, 'title', ''), getattr(spec, 'summary', '')]
    parts += [getattr(r, 'text', '') for r in getattr(spec, 'requirements', ()) or ()]
    parts += [getattr(a, 'text', '') for a in getattr(spec, 'acceptance', ()) or ()]
    return ' '.join(str(p) for p in parts)


@dataclass
class SkillContext:
    """One build's view of its product kind, shared by the architect, generator and repair agents of that build.

    `observing=False` is the context of an agent that nobody gave a shared one (the modification path builds its agents
    that way): it observes nothing, selects nothing and returns the old prompt, exactly as before this module. A spec of
    an existing product says nothing about what the customer's change asks for (review of #818, finding 1)."""
    kind: str = KIND_UNKNOWN
    basis: str = 'nothing observed yet'
    observing: bool = True
    mentions_game: bool = False
    focus_on: bool = False         # stage B (OMNI_SKILL_FOCUS), decided by the one who makes the build's context (investor_app._live_components reads the flag once, where a mistyped value raises before any paid call)
    records: list[dict] = field(default_factory=list)

    def observe(self, kind: str, basis: str) -> None:
        # content_site is the most specific thing the platform records, so it wins over web; unknown never replaces a kind.
        if not self.observing or kind == KIND_UNKNOWN:
            return
        if self.kind in (KIND_UNKNOWN, KIND_WEB) or kind == self.kind:
            self.kind, self.basis = kind, basis

    def observe_prompt(self, prompt: str) -> None:
        if self.observing:
            self.mentions_game = self.mentions_game or bool(_GAME_WORDS.search(prompt or ''))
        self.observe(*kind_from_prompt(prompt))

    def observe_spec(self, spec) -> None:
        if self.observing:
            self.mentions_game = self.mentions_game or bool(_GAME_WORDS.search(_spec_text(spec)))
        self.observe(*kind_from_spec(spec))

    def system(self, role: str, base: str, default: str, failures=None) -> str:
        """The system prompt of `role` for this build. `default` is the old whole prompt (base + every skill of the
        role); it is returned byte for byte whenever nothing is left out, so an unknown kind changes nothing.
        `failures` are the failures of a repair round; they matter only when the context was made with focus_on (the flag OMNI_SKILL_FOCUS, off by default)."""
        if not self.observing:
            return default
        focus = None
        if role == SR.ROLE_REPAIR and failures and self.focus_on:
            named, every = failed_skills(failures)
            if self.kind == KIND_UNKNOWN:
                log.info('skill_selection: repair round not focused (the product kind is unknown); every skill is loaded')
            elif every:
                focus = named
            else:
                log.info('skill_selection: repair round not focused (a failure names no skill of the repair role); every skill is loaded')
        selection = select(role, self.kind, self.mentions_game, focus)
        self._record(selection)
        if not selection.skipped:
            return default
        return base + guidance_text(role, selection)

    def record_page(self, selection: Selection) -> None:
        """The free page's writer has a prompt of its own (site_content.free_page_skills): its skills, for the evidence."""
        if self.observing:
            self._record(selection)

    def _record(self, selection: Selection) -> None:
        entry = {**selection.to_dict(), 'basis': self.basis}
        if selection.fallback:
            log.warning('skill_selection: product kind unknown (%s); loading every %s skill as before', self.basis, selection.role)
        if entry not in self.records:
            self.records.append(entry)
        del self.records[:-40]

    def evidence(self) -> dict:
        out = {'kind': self.kind, 'basis': self.basis, 'mentions_game': self.mentions_game, 'selections': list(self.records),
               'rule': 'a skill is left out only where skill_selection.NOT_FOR names the reason; kind unknown loads every skill'}
        if not self.records:
            out['note'] = ('no prompt of this build was composed through skill_selection: the build\'s route wrote it with '
                           'its own agents (the site-content library route, the crew, a game), or its agents never ran')
        return out
