"""The design crew on the 2D game builder (the owner, 2026-12-14: "the design crew must be in EVERY build ... Unify the
routes", and of games: "צוות העיצוב יתחיל לעבוד על זה"). The same art director as the website crew and the code builder
(art_director.ArtDirector, the `game` profile of design_brief), the same bounds, the same failures; no second system.

Where it enters, and why there. The game builder (game_kit/builder.py) has no design stage: GameArchitect writes the spec
with no model call, and GameGenerator's ONE call writes the definition -- its palette and its art theme -- from the customer's
request alone. The brief must exist before that call and must bind it:

  1. GameCrewArchitect wraps GameArchitect (installed by site_content.install right after the engine is built, so every
     install that wraps the architect later wraps this one, as crew_stage.CrewSpecArchitect on the code builder). On the
     build's first spec the director makes ONE call on the `architecture` stage (+ at most ONE correction), through the
     build's routed gateway with an exact 16,000-token cap. A brief still invalid after its correction raises
     DesignBriefInvalid ('site_content_invalid'); a model that never answers in shape ends as the router's own failure
     ('model_bad_output' or 'model_unavailable'); a prompt the platform cannot read for it is SiteRenderDefect. No fallback.
  2. The validated brief is set on the game's state as its GameCrew (GameState.crew). The builder's ONE definition call --
     and its corrective call, and every repair -- then carries the brief (GameCrew.payload: the idea, the world, the voice,
     the palette, the sound, the art style) with the rule that binds it, and the builder refuses a definition that drifts
     (GameCrew.check: the palette is the brief's six colours exactly, the sound is the brief's, the art theme is the brief's
     style anchor). A drifting definition is a problem the model is told in the builder's own corrective call; a second
     drifting answer fails the build as every invalid definition does. The colours the customer stated are in the brief
     (validate_game: each is one of the six, unchanged), so they reach the game unchanged.
  3. The spec carries the brief as the non-mandatory requirement DESIGN-BRIEF-GAME (REQUIREMENT, this crew's own id: never
     the content route's DESIGN-BRIEF nor the code crew's DESIGN-BRIEF-CODE). A build resumed from its checkpoint restores
     the brief from that spec (resume()) and asks the director NOTHING.

Why not inside GameGenerator alone: the architect is the stage every builder's crew enters at (the code builder's too), its
spec is what a checkpoint keeps (so a resume restores the brief with no call), and the generator, the repairer and the
corrective call share one function (_definition_from_model), so one hook binds all three.

Not here (the owner's decision, not this module's): fonts and an interface block. The game's schema has neither; the brief
holds only what the definition can hold today. The pictures are a CHARACTER BIBLE (the owner, 2026-12-14: "חשוב מאוד שהסוכן
ידע לייצר מצב של עקביות בדמויות"): `style_anchor` (validated) binds the definition's art theme, which the art layer reads
today, and every role's prompt in `art` begins with the anchor verbatim. art_prompts(state) -- {role:
prompt} from GameState.crew, the same five strings as build_jobs.evidence_json.site_route.crew.art_prompts -- is recorded as
EVIDENCE ONLY: nothing reads it yet, game_kit/art.py is unchanged and still builds every image from its fixed per-role
template plus the theme, so only style_anchor (through art_theme) reaches the images today. Wiring the five prompts into the
image calls is the game-art work, not done here.

Scope: OMNI_SITE_CREW_GAME = off | owner (default off; any other value raises) AND site_content.crew_on (OMNI_SITE_CREW=owner
and pricing.owner_account). With the flag off the build is byte-identical to one without this module. A raw request (no
approved brief) has nothing to direct: said in the evidence, no call made. The game's gates (game_probe and its solver
proof, the production verification chain) run on the result unchanged.
"""
from __future__ import annotations

import json
import logging
import re

from . import design_brief as DB

BUILDER = 'game'
REQUIREMENT = 'DESIGN-BRIEF-GAME'
_LOG = logging.getLogger(__name__)
# the approved brief's lines that quote the customer on a game (discovery.requirements_text; facts.CUSTOMER_LINES holds the
# site's), and the Design line's colour clause (discovery: "requested colour description" is the customer's words)
_LINES = ('Audience:', 'Main action:', 'Screens:', 'Game (what the player does; how they win and lose):',
          'Levels and difficulty:', 'Controls:', "Picture subject (the customer's answer):",
          'Visual references (inspiration only):')
_DESIGN = re.compile(r'(?m)^Design: (.+)$')
_DESCRIBED = re.compile(r'''requested colour description (?:'([^'\n]*)'|"([^"\n]*)")''')
_PALETTE = re.compile(r'\bpalette (#[0-9a-fA-F]{6}(?:, #[0-9a-fA-F]{6})*)')
_BRIEF_FOR_GENERATOR = ('idea', 'world', 'voice', 'palette', 'sound', 'style_anchor', 'signature', 'not')
RULE = ('design_brief is the art director\'s brief for this game. Write the game from it: definition.palette is EXACTLY '
        'design_brief.palette (the same six colours, each unchanged), definition.sound is design_brief.sound, art_theme is '
        'design_brief.style_anchor word for word, the title and the texts speak in design_brief.voice and fit design_brief.world. '
        'A definition with other colours, another sound or another art theme is refused. The brief never changes how the '
        'game plays: choose the kind, the levels and the rules from the customer\'s request as always.')


def _approved(prompt: str) -> str:
    from ..g_apple import BRIEF_MARK
    parts = (prompt or '').split(BRIEF_MARK, 1)
    return parts[1] if len(parts) == 2 else ''


def customer_words(prompt: str) -> str:
    """The customer's own words in a game's approved prompt: the request before the brief, the brief lines that quote the
    customer (labels removed) and how they named their colours."""
    from . import facts as Fx
    out = [Fx.request_text(prompt)]
    for line in _approved(prompt).splitlines():
        line = line.strip()
        label = next((lb for lb in _LINES if line.startswith(lb)), None)
        if label:
            out.append(line[len(label):].strip())
    said = stated_colours(prompt)[1]
    if said:
        out.append(said)
    return '\n'.join(x for x in out if x)


def stated_colours(prompt: str) -> tuple[list[str], str | None]:
    """(the colours the customer stated, as #rrggbb, in the Design line's order; the words they used). Only a Design line
    that carries "requested colour description" states colours (discovery.requirements_text; part_ledger reads it the same
    way): a palette the platform chose ("the customer stated no colour") locks nothing."""
    m = _DESIGN.search(_approved(prompt))
    if not m:
        return [], None
    described = _DESCRIBED.search(m.group(1))
    if not described:
        return [], None
    words = described.group(1) if described.group(1) is not None else described.group(2)
    palette = _PALETTE.search(m.group(1))
    colours = [c.lower() for c in palette.group(1).split(', ')] if palette else []
    return list(dict.fromkeys(colours)), words


def _script(prompt: str) -> str:
    from .crew_stage import _script as script
    return script(prompt)


def game_contract(brief: dict) -> dict:
    """What the definition must hold, from the brief: the six colours, the sound and the art theme (its fingerprint is the
    evidence's `contract`)."""
    contract = {'palette': {k: v.lower() for k, v in brief['palette'].items()}, 'sound': brief['sound'],
                'art_theme': ' '.join(brief['style_anchor'].split())}
    return {**contract, 'fingerprint': DB.fingerprint(contract)}


class GameCrew:
    """The brief as the game builder reads it (GameState.crew): what each definition call carries, and the check every
    definition passes before it is played."""

    def __init__(self, brief: dict):
        self.brief = brief
        self.contract = game_contract(brief)
        self.refused: list[list[str]] = []       # every drifting definition the builder refused, for the evidence

    def payload(self, user: dict) -> dict:
        return {**user, 'design_brief': {k: self.brief[k] for k in _BRIEF_FOR_GENERATOR}, 'design_rule': RULE}

    def check(self, defn: dict, theme: str) -> list[str]:
        """[] when the definition holds the brief's contract, else every drift, as the builder's problems (InvalidGame)."""
        problems = []
        want = self.contract['palette']
        palette = defn.get('palette')
        got = {k: str(v).lower() for k, v in (palette if isinstance(palette, dict) else {}).items()}
        for key in sorted(want):
            if got.get(key) != want[key]:
                problems.append(f"palette.{key} is {got.get(key)!r}; the design brief's is {want[key]}: use the brief's "
                                f'six colours exactly')
        if defn.get('sound') is not self.contract['sound']:
            problems.append(f"sound is {defn.get('sound')!r}; the design brief's is {self.contract['sound']}")
        if ' '.join(str(theme or '').split()) != self.contract['art_theme']:
            problems.append(f"art_theme must be the design brief's style_anchor word for word: {self.contract['art_theme']!r}")
        if problems:
            self.refused.append(problems)
            _LOG.warning('SITE_CREW_GAME_DEFINITION_DRIFT %s', '; '.join(problems)[:300])
        return problems


def art_prompts(state) -> dict | None:
    """{role: one English image prompt}: the character bible's prompts, each beginning with the style
    anchor verbatim (validate_game holds it); None when the crew is not on this game. Evidence only: no image call reads it yet."""
    crew = getattr(state, 'crew', None)
    if crew is None:
        return None
    return {role: ' '.join(text.split()) for role, text in crew.brief['art'].items()}


def bible(brief: dict) -> dict:
    """The character bible as the evidence names it: the anchor, its fingerprint and the fingerprint of anchor and prompts."""
    anchor = ' '.join(brief['style_anchor'].split())
    return {'style_anchor': anchor, 'anchor_fingerprint': DB.fingerprint({'style_anchor': anchor}),
            'fingerprint': DB.fingerprint({'style_anchor': anchor, 'art': brief['art']})}


def free_game(core) -> bool:
    """True on a game the model writes freely (game_free): its writer reads the customer's request, never GameState.crew."""
    from ..game_free.builder import FreeState
    return isinstance(vars(core).get('game_state'), FreeState)


class GameCrewArchitect:
    """Wraps the game's architect: the art director writes the brief before the spec, the game's state carries it to every
    definition call, and the spec carries it for a resume."""

    def __init__(self, inner, core, director):
        self._inner, self.core, self.director = inner, core, director
        self.applied = None             # the brief: the director is asked once per build
        self.went_on = False            # a free game that goes on with no brief: the director is not asked again

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def create_spec(self, prompt, *args, **kwargs):
        from .crew_stage import with_brief
        if self.applied is None and not self.went_on:
            self.applied = self._direct_free() if free_game(self.core) else self._direct()
        spec = self._inner.create_spec(prompt, *args, **kwargs)
        return spec if self.applied is None else with_brief(spec, self.applied, REQUIREMENT)

    def _direct_free(self) -> dict | None:
        """A free game is written from the customer's request and nothing in it reads this brief: a brief that could not be made is recorded and
        the game goes on without it. A stop, a deadline or the build's own end still ends the build."""
        from ..verification_verdict import reraise_control
        try:
            return self._direct()
        except Exception as exc:
            reraise_control(exc)
            self.went_on = True
            self.core.site_crew_game.update(status='not_applied', went_on=f'{type(exc).__name__}: {exc}'[:500])
            _LOG.warning('SITE_CREW_GAME_WENT_ON_WITHOUT_BRIEF %s: %s', type(exc).__name__, str(exc)[:300])
            return None

    def _direct(self) -> dict:
        from .agents import SiteRenderDefect
        from .art_director import DesignBriefInvalid, build_game_payload
        core, director = self.core, self.director
        record = core.site_crew_game
        approved = core.site_crew_game_prompt
        try:                                  # what the director reads; a prompt the platform cannot read stops loudly
            customer = customer_words(approved)
            locked, words = stated_colours(approved)
            if free_game(core):               # its brief names the clothes and the hair of its people: they are not the six colours of the page
                locked = []
            script = _script(approved)
        except Exception as exc:
            record.update(status='failed', calls=director.calls, defect=f'{type(exc).__name__}: {exc}'[:500])
            raise SiteRenderDefect(f'the approved brief cannot be read for the art director: {exc}') from exc

        def check(candidate):
            return DB.validate_game(candidate, customer=customer, script=script, locked=locked)
        record.update(locked_colours=locked, colour_words=words, rounds=director.rounds)
        payload = build_game_payload(customer, locked=locked, colour_words=words, script=script)
        try:
            brief = director.direct(payload, check=check)
        except Exception as exc:              # a refused brief, or the gateway's own error: the calls made are recorded
            record.update(status='failed', calls=director.calls,
                          **({'problems': exc.problems} if isinstance(exc, DesignBriefInvalid) else {'error': type(exc).__name__}))
            _LOG.error('SITE_CREW_GAME_FAILED calls=%s %s: %s', director.calls, type(exc).__name__, str(exc)[:300])
            raise
        crew = GameCrew(brief)
        core.game_state.crew = crew
        record.update(status='applied', calls=director.calls, brief=brief, fingerprint=DB.fingerprint(brief),
                      contract=crew.contract['fingerprint'], palette=crew.contract['palette'],
                      art_prompts=art_prompts(core.game_state), character_bible=bible(brief))
        _LOG.info('SITE_CREW builder=game brief=%s contract=%s', record['fingerprint'], record['contract'])
        return brief


def install(engine, *, prompt: str, gateway) -> bool:
    """On a game build of the owner's account with the flag on: wrap the game's architect. Called by site_content.install
    right after components_factory(), before every install that wraps the architect. Returns whether it was installed; a
    raw request is recorded as not run, with its reason."""
    from ..attempt_ledger import TaskTaggedGateway
    from ..g_apple import BRIEF_MARK
    from .art_director import ArtDirector
    core = getattr(engine, 'core', engine)
    core.site_crew_game = record = {'builder': BUILDER, 'schema': DB.SCHEMA}
    if BRIEF_MARK not in (prompt or ''):
        record.update(status='not_run', reason='a raw request: no approved brief to direct')
        _LOG.warning('SITE_CREW_GAME_NOT_RUN a raw request has no approved brief')
        return False
    director = ArtDirector(TaskTaggedGateway(gateway, 'architecture'), profile=DB.GAME)
    core.site_crew_game_prompt = prompt
    core.site_crew_game_director = director
    core.architect = GameCrewArchitect(core.architect, core, director)
    record['status'] = 'installed'
    _LOG.info('SITE_CREW_GAME_INSTALLED builder=game')
    return True


def resume(engine, spec, *, prompt: str | None = None) -> bool:
    """A game resumed from its checkpoint skips the architect: the brief its stored spec carries is set on the game's state
    again, and the director is asked NOTHING (a second brief would bind the game to other colours than its spec's). The
    spec decides, not this run's flags: a spec written with the brief is restored even when the crew is not installed on
    this run. Only this crew's own id is read (REQUIREMENT): a content-route or code-builder brief is never this one, and a
    spec with a game brief on an engine that is not a game is a defect, raised. Returns whether a brief was restored."""
    from ..g_apple import BRIEF_MARK
    from .agents import SiteRenderDefect
    core = getattr(engine, 'core', engine)
    record = getattr(core, 'site_crew_game', None)
    director = getattr(core, 'site_crew_game_director', None)
    installed = isinstance(record, dict) and director is not None
    calls = director.calls if director is not None else 0
    texts = [r.text for r in (getattr(spec, 'requirements', None) or ()) if r.id == REQUIREMENT]
    if not texts:
        if installed:
            record.update(status='resumed_without_brief', calls=calls, restored_from_spec=False,
                          note='the stored spec carries no design brief (it was written before the crew ran on this build): '
                               'the director is not asked, and the game is written with no brief')
            _LOG.warning('SITE_CREW_GAME_RESUMED_WITHOUT_BRIEF')
        return False
    state = vars(core).get('game_state')
    if state is None:
        raise SiteRenderDefect(f'the stored spec carries a game design brief ({REQUIREMENT}) but this build is not a game')
    if free_game(core):                 # nothing in a free game reads the brief: it is never a reason to stop a build that continues
        if installed:
            record.update(status='resumed_without_brief', calls=calls, restored_from_spec=False, note='a free game reads no design brief')
        return False
    approved = getattr(core, 'site_crew_game_prompt', None) or prompt
    if not installed:
        core.site_crew_game = record = {'builder': BUILDER, 'schema': DB.SCHEMA, 'installed': False,
                                        'note': 'the crew is not installed on this run; the brief the stored spec '
                                                'carries is restored all the same: the spec was written from it'}
        from . import Route, LEGACY
        if getattr(core, 'site_route', None) is None:
            core.site_route = Route(LEGACY, 'game')          # the evidence (site_route.crew) is where the crew is read
    if not approved or BRIEF_MARK not in approved:
        record.update(status='failed', restored_from_spec=True, calls=calls,
                      defect='the stored spec carries a design brief, but this run has no approved brief to check it against')
        raise SiteRenderDefect('the game design brief stored in the spec cannot be checked: this run has no approved brief')
    try:
        stored = json.loads(texts[0].split('\n', 1)[1])
        if not isinstance(stored, dict):
            raise ValueError(f'a {type(stored).__name__}, not a brief')
    except (IndexError, ValueError) as exc:
        record.update(status='failed', restored_from_spec=True, calls=calls, defect=f'{type(exc).__name__}: {exc}'[:500])
        raise SiteRenderDefect(f'the game design brief stored in the spec cannot be read: {exc}') from exc
    problems = DB.validate_game(stored, customer=customer_words(approved), script=_script(approved),
                                locked=stated_colours(approved)[0])
    if problems:
        record.update(status='failed', problems=problems, restored_from_spec=True, calls=calls)
        raise SiteRenderDefect(f'the game design brief stored in the spec no longer validates: {problems[:3]}')
    state.crew = crew = GameCrew(stored)
    record.update(status='applied', restored_from_spec=True, calls=calls, brief=stored, fingerprint=DB.fingerprint(stored),
                  contract=crew.contract['fingerprint'], palette=crew.contract['palette'], art_prompts=art_prompts(state),
                  character_bible=bible(stored))
    _LOG.info('SITE_CREW builder=game restored brief=%s contract=%s', record['fingerprint'], record['contract'])
    return True


def report(core) -> dict | None:
    """The evidence (site_route.crew on a game build): None when the crew was not installed on this build. Each call's model,
    tokens and cost are the router's own records (usage); `models` and `cost_usd` sum them."""
    record = getattr(core, 'site_crew_game', None)
    if not isinstance(record, dict):
        return None
    out = dict(record)
    director = getattr(core, 'site_crew_game_director', None)
    if director is not None:
        out['calls'] = director.calls
        out['usage'] = list(director.usage)
        attempts = [a for u in director.usage for a in u.get('attempts', ())]
        out['models'] = [{'role': u['role'], 'models': [a['model'] for a in u.get('attempts', ())]} for u in director.usage]
        costs = [a['metered_cost_usd'] for a in attempts if a.get('metered_cost_usd') is not None]
        from decimal import Decimal
        out['cost_usd'] = str(sum((Decimal(c) for c in costs), Decimal('0'))) if costs else None
    state = vars(core).get('game_state')
    crew = getattr(state, 'crew', None)
    if crew is not None:
        out['definitions_refused'] = list(crew.refused)
    return out
