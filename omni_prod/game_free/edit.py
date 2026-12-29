"""A change to a free-form game that was already built (stage 1: no new pictures). OMNI_GAME_FREE_EDIT=owner, the owner's account only.

The general change road (modification_engine) was made for sites and apps: it shows the model only files under 16,000 characters, so it never sees
game.js (45-102 thousand) or index.html (the kit's 105,150 characters plus the code), and it does not play the game. This module is the game's road:

  the model gets the WHOLE current game.js and the change, and answers in the build's own shape (title, lang, design_notes, code);
  the answer goes through the build's own _parse and guard (builder._model); build_page makes index.html from the code, in code, never the model;
  every other file of the version (the generated pictures, the customer's photos, .omni/art.json) is carried unchanged: no picture is asked for,
  nothing is drawn again, nothing is paid to the picture provider;
  the verification chain is the build's, with FreeProbeExecutor as its game stage; the quality, security and rights gates are the modification
  engine's own (CandidateModificationEngine._evaluate_gates), not a copy.

A change that fails a gate is not delivered; a change that leaves game.js as it was is not a candidate (status failed, not billed).
Reached only through worker_tasks.game_edit_engine_for; with the flag off, or for a version that is not a free game, nothing here runs.
"""
from __future__ import annotations

import json

from ..autonomous_core import AutonomousProductEngine
from ..change_policy import ChangeAssessment
from ..modification_diff import diff_modification
from ..modification_engine import CandidateModificationEngine, CandidateOutcome
from ..product_spec import ProductSpec
from ..repository_patch import parse_patch
from .. import game_studio_art as GA
from ..game_parts import NOTE
from . import builder as B
from . import continue_game as CG
from .assemble import build_page
from .assemble import KIT_RECORD, with_kit_record
from .prompt import FIX, KEEP, SYSTEM

KIND = 'game_edit'
HISTORY_ENTRIES, HISTORY_CHARS = 10, 2000

EDIT = ('This game was already built, played and accepted by the customer. The customer now asks for ONE change, in "change_request". Return the whole game in the same '
        'JSON shape with ONLY that change made to "current_code". Keep everything else exactly as it is: the rules, every stage, the look, the texts, the controls, the sound '
        'and the idea. Do not simplify or shorten the game, do not rename things that are not part of the change, and keep the language. If the change is a bug, find its cause in the '
        'code and fix that cause. The pictures of this game (listed in "existing_art") are already made and stay: keep every call that draws them exactly as the code does; '
        'do not add a new picture role: a change cannot add a new character, because nothing is drawn by code and no new picture is made. Use the picture of a role that already exists '
        '(existing_art.sprite_roles) for what the customer asks, or leave that part out and say in design_notes that a new character is not supported yet.')


def is_free_game(repository) -> bool:
    """True for a version the free game builder made: its design file says so and it carries the game's code and page."""
    try:
        notes = json.loads(repository[B.NOTES_FILE])
    except (KeyError, TypeError, ValueError):
        return False
    return (isinstance(notes, dict) and notes.get('builder') == B.BUILDER_FREE_GAME_V1
            and isinstance(repository.get(B.CODE_FILE), str) and isinstance(repository.get(B.PAGE_FILE), str))


def _existing_art(repository: dict) -> dict:
    art = B.art_paths(repository)
    return {**({'bars': NOTE} if art.get('ui') else {}), 'hero': bool(art['hero']), 'stages': len(art['stages']), 'sprite_roles': sorted(art['sprites']), 'customer_photos': len(B.photo_paths(repository)),
            'use': 'g.hero(), g.stage(i), g.drawSprite(c, role, x, feetY, height, opts, fallbackFn) and g.photo(i) draw them, as current_code already does; '
                       'g.groundY(i, frac, fallback) is the y of the drawn floor of stage i: a character that floats or sinks stands on it instead of on a fixed number (call it in every update or draw, never store it; frac 0 is the far edge of the floor, 1 the near edge, a missing frac is 1; keep g.cam.y at 0 and g.cam.zoom at 1). '
                   'A character that faces the wrong way (he walks or strikes backwards) is put right by mirror: ["the role"] in the definition of Studio.game: its pictures and videos are drawn flipped, nothing is bought'}


def _files(state: B.FreeState, base: dict) -> dict[str, str]:
    """The files this change writes: game.js, index.html (assembled from the code), .omni/design.json and, when the code now draws a role nobody drew a
    picture for, the fallback row in .omni/art.json. Everything else of the version is NOT in the patch: it stays as it was."""
    notes = json.loads(base[B.NOTES_FILE])
    history = [h for h in notes.get('design_notes_history', []) if isinstance(h, str)]
    if state.notes != notes.get('design_notes') and notes.get('design_notes'):
        history.append(str(notes['design_notes'])[:HISTORY_CHARS])      # the notes this change replaces are kept, not lost
    history = history[-HISTORY_ENTRIES:]                      # bounded: the newest HISTORY_ENTRIES notes, each cut at HISTORY_CHARS
    notes.update({'title': state.title, 'lang': state.lang, 'design_notes': state.notes})
    if history:
        notes['design_notes_history'] = history
    page = (B.unchecked_page(state.code) if state.rejection else
            build_page(state.code, title=state.title, lang=state.lang, photos=B.photo_paths(base), art=B.art_paths(base), max_chars=B.limits_for(state.owner)[0], phone=B._phone_play(state), buttons=B._buttons(state)))
    if state.rejection:
        notes.pop(KIT_RECORD, None)
    else:
        notes = with_kit_record(notes, roster=bool((B.art_paths(base) or {}).get('roster')))
    files = {B.PAGE_FILE: page, B.CODE_FILE: state.code, B.NOTES_FILE: json.dumps(notes, ensure_ascii=False, indent=1) + '\n'}
    if B.ART_FILE in base:
        try:
            art = json.loads(base[B.ART_FILE])
            rows = [dict(r) for r in art.get('roles', [])]
            new = sorted(GA.sprite_roles_in(state.code) - {r['role'] for r in rows})
            for role in new:
                rows.append({'role': role, 'kind': None, 'source': 'fallback', 'reason': 'not asked: a change after the build, no new pictures are asked', 'quoted_usd': None, 'path': None})
            # S4: the file is in EVERY patch, computed from the base version and the CURRENT code. A repair round that removes a role an earlier round
            # drew must not leave that round's row behind. With no new role the content is the base's own, byte for byte.
            files[B.ART_FILE] = base[B.ART_FILE]
            if new:
                art.update(roles=rows, fallbacks=[r['role'] for r in rows if r['source'] == 'fallback'])
                files[B.ART_FILE] = json.dumps(art, ensure_ascii=False, indent=1) + '\n'
        except (ValueError, AttributeError, KeyError, TypeError):
            pass                       # an art file that cannot be read stays as it is: the change does not rewrite what it cannot read
    return files


def _patch(state: B.FreeState, base: dict, got: tuple, *, whole: bool):
    state.title, state.lang, state.notes, state.code = got
    files = _files(state, base)
    if whole:                          # the engine starts from an empty repository: the first patch is the whole version
        files = {**{p: c for p, c in base.items() if p not in files}, **files}
    return parse_patch({'files': [{'path': p, 'content': c} for p, c in files.items()]})


class _SameSpec:
    """The engine's architect: a change does not make a new spec (a free repair never does, modification_engine.propose)."""
    def __init__(self, spec: ProductSpec):
        self.spec = spec

    def create_spec(self, prompt: str, **_ignored) -> ProductSpec:
        return self.spec


class FreeEditGenerator:
    def __init__(self, gateway, state: B.FreeState, base: dict, followup: str, more: str = '', instead: str | None = None):
        self.gateway, self.state, self.base, self.followup = gateway, state, base, followup
        self.more, self.instead = more, instead          # an addition (continue_game.py): more to say after EDIT, or what is said instead of it

    def generate(self, spec: ProductSpec) -> tuple:
        tail = (KEEP if self.state.has_pictures else '') + B.shorten_note(self.state.code, B.limits_for(self.state.owner)[0])
        ask = {'customer_request': self.state.request, 'change_request': self.followup, 'current_code': self.state.code,
                                                  'title': self.state.title, 'lang': self.state.lang, 'existing_art': _existing_art(self.base), 'instruction': EDIT + self.more + tail}
        if self.instead is not None:
            ask['instruction'] = self.instead + tail
        got = B._model(self.gateway, self.state, ask)
        return _patch(self.state, self.base, got, whole=True)


class FreeEditRepairer:
    def __init__(self, gateway, state: B.FreeState, base: dict, followup: str):
        self.gateway, self.state, self.base, self.followup = gateway, state, base, followup

    def repair(self, *, spec: ProductSpec, repo_summary: dict, failures: list[dict]) -> tuple:
        findings = [{'id': f.get('acceptance_id'), 'message': str(f.get('message', ''))[:700]} for f in failures[:14]]
        if self.state.rejection:
            findings.insert(0, {'id': 'GAME_CODE_REFUSED', 'message': ('the checker refused your game code: ' + '; '.join(self.state.rejection))[:1400]})
        got = B._model(self.gateway, self.state, {'customer_request': self.state.request, 'change_request': self.followup, 'current_code': self.state.code,
                                                  'title': self.state.title, 'lang': self.state.lang, 'existing_art': _existing_art(self.base), 'findings': findings,
                                                  'instruction': FIX + ' This is still the one change in change_request: keep the rest of the game as it is.' + (KEEP if self.state.has_pictures else '') + ' '
                                                  + B.shorten_note(self.state.code, B.limits_for(self.state.owner)[0])})
        return _patch(self.state, self.base, got, whole=False)


class FreeGameEditEngine:
    """propose() has the signature of CandidateModificationEngine.propose and returns its CandidateOutcome (kind 'game_edit')."""

    def __init__(self, gateway, *, modification_id: str, verification, sandbox=None, executor_wrapper=None, owner: bool = False, max_repair_rounds: int = 3,
                 quality_fn, security_fn, rights_engine, min_quality: int = 80, probe=None, art_plan=None, control=None, words: str | None = None):
        if verification is None:
            raise ValueError('a game change needs its verification chain (verification=...): the probe alone leaves the other stages unrun')
        self.gateway, self.modification_id, self.verification, self.sandbox, self.executor_wrapper = gateway, modification_id, verification, sandbox, executor_wrapper
        self.owner, self.max_repair_rounds, self.probe = bool(owner), int(max_repair_rounds), probe
        self.gates = CandidateModificationEngine(classifier=None, repairer=None, executor=None, evolver=None, quality_fn=quality_fn, security_fn=security_fn,
                                                 rights_engine=rights_engine, min_quality=min_quality)
        self.executor = None
        self.state = None
        self.art_plan = art_plan          # continue_game.art_plans: only an approved addition buys pictures
        self.words = words                # what the customer wrote, when the followup is the mark of a plan (continue_game.the_request)
        self.watch_pictures = None       # called with the state of an addition once its ArtPlan is there and before anything is bought: who judges the descriptions wraps its provider
        self.control = control            # the change's BuildControl: its owner's stop, its time budget and its live log

    def propose(self, *, spec: ProductSpec, repository: dict, followup: str, target_markets: tuple = ('US', 'EU', 'IL'), rights_evidence: tuple = ()) -> CandidateOutcome:
        if not followup.strip():
            raise ValueError('followup cannot be empty')
        if not is_free_game(repository):
            raise ValueError('this version is not a free-form game: nothing to change through the game road')
        from ..attempt_ledger import TaskTaggedGateway
        from .flag import phone_play_enabled, repo_chars
        phone_play_enabled(self.owner)             # an unknown value raises here, before anything is paid for
        from .flag import buttons_enabled
        buttons_enabled(self.owner)
        notes = json.loads(repository[B.NOTES_FILE])
        state = B.FreeState(build_id=self.modification_id, owner=self.owner, rejected_rounds=min(B.REJECTED_ROUNDS, max(1, self.max_repair_rounds)))
        state.code, state.title, state.lang, state.notes = repository[B.CODE_FILE], str(notes.get('title') or 'game'), str(notes.get('lang') or 'he'), str(notes.get('design_notes') or '')
        state.edit = True
        state.phone = B.PHONE_MARK in repository[B.PAGE_FILE]          # a change keeps the page it was built as (gate_replay judges so): a game without phone play is not refused over its checks
        state.buttons = B.BUTTONS_MARK in repository[B.PAGE_FILE]          # and so for its action buttons (OMNI_GAME_BUTTONS)
        state.request = f'{spec.summary}\n\nTHE CUSTOMER NOW ASKS FOR THIS CHANGE: {followup}'
        if CG.enabled(self.owner):          # OMNI_GAME_CONTINUE: an addition is proposed first, and built only for the mark of the approved plan
            if (again := CG.AGAIN.fullmatch(followup.strip())):          # the same plan once more: a new estimate, no model and no purchase
                return CG.propose_again(self, spec=spec, repository=repository, state=state, digest=again[1], target_markets=target_markets, rights_evidence=rights_evidence)
            if (mark := CG.MARK.fullmatch(followup.strip())):
                return CG.build(self, spec=spec, repository=repository, digest=mark[1], state=state, target_markets=target_markets, rights_evidence=rights_evidence)
            try:
                result, _ = self.road(spec, repository, followup, state, more=CG.ask_for(repository), gateway=CG.Listening(self.gateway, asks=True), check=CG.reads_packs(self, repository))
            except CG.Asked as asked:
                try:
                    return CG.proposal(self, spec=spec, repository=repository, state=state, answer=asked.answer, followup=followup, target_markets=target_markets, rights_evidence=rights_evidence)
                except CG.Plain:          # nothing new was named: it is a change of the game
                    result, _ = self.road(spec, repository, followup, state, check=CG.reads_packs(self, repository))
        elif CG.digest_in(followup) is not None:          # the worker refuses it before this (continue_game.the_request)
            raise CG.Refused('the mark of an addition reached an engine with OMNI_GAME_CONTINUE off: it is not a request and no model reads it')
        else:
            result, _ = self.road(spec, repository, followup, state, check=CG.reads_packs(self, repository))
        candidate = dict(result.repository)
        assessment = ChangeAssessment('change_request', 'a change to a free-form game (game_free/edit.py): the whole game code rewritten with only the asked change', (), True)
        gates = self.gates._evaluate_gates(report=result.report, spec=spec, repository=candidate, followup=followup,
                                           target_markets=target_markets, rights_evidence=rights_evidence)
        diff = diff_modification(old_repository=repository, new_repository=candidate, old_spec=spec, new_spec=spec)
        unchanged = candidate.get(B.CODE_FILE) == repository[B.CODE_FILE]          # the same game.js is no change, whatever else was rewritten
        status = 'ready_for_review' if gates.passed and not unchanged else 'failed'
        if status != 'ready_for_review':          # a change the platform proposed and its own gates rejected (or that changed nothing) is not billed
            assessment = ChangeAssessment(assessment.category, assessment.reason, (), False)
        return CandidateOutcome(status, assessment, repository, spec, candidate, spec, result.repair_rounds, result.report, gates, diff, assessment.billable, KIND)


    def verifier(self, state: B.FreeState, spec: ProductSpec):
        """The verification chain with the free game's probe as its game stage, held to `state`."""
        probe = B.FreeProbeExecutor(self.probe, self.sandbox)
        probe.state = state
        chain = self.verification(probe.attach)
        executor = self.executor_wrapper(chain) if self.executor_wrapper else chain
        return _Verifier(executor, probe)

    def road(self, spec: ProductSpec, base: dict, followup: str, state: B.FreeState, *, more: str = '', instead: str | None = None, gateway=None, check=None):
        """(the engine's result, its executor) of one change of `base`."""
        gateway = gateway if gateway is not None else self.gateway
        verifier = self.verifier(state, spec)
        probe, executor = verifier.probe, verifier.executor
        if check is not None:
            executor = CG.Checked(executor, check)
        from ..attempt_ledger import TaskTaggedGateway
        from .flag import repo_chars
        engine = AutonomousProductEngine(
            architect=_SameSpec(spec), generator=FreeEditGenerator(TaskTaggedGateway(gateway, 'modification'), state, base, followup, more, instead),
            repairer=FreeEditRepairer(TaskTaggedGateway(gateway, 'repair'), state, base, followup),
            executor=executor, max_repair_rounds=self.max_repair_rounds, repair_ceiling=max(3, self.max_repair_rounds))
        engine.no_progress_retries = 1
        engine.max_repo_chars = repo_chars(state.owner)
        if state.owner:          # a game of his that was built under a higher ceiling (OMNI_GAME_REPO_CHARS since turned off) stays editable
            from ..game_motion import RESERVE_CHARS
            engine.max_repo_chars = max(engine.max_repo_chars, sum(map(len, base.values())) + RESERVE_CHARS)
        pictures = B.art_paths(base)
        state.has_pictures = bool(pictures['hero'] or pictures['stages'] or pictures['sprites'])      # its writer is never taught to draw in code (builder._system)
        engine.game_state = state
        probe.core = engine
        self.executor, self.state = executor, state
        return engine.build(followup), executor


class _Verifier:
    """The chain and the probe it holds: .execute runs the chain."""
    def __init__(self, executor, probe):
        self.executor, self.probe = executor, probe
        probe.core = None

    def execute(self, *, repository: dict, spec: ProductSpec):
        return self.executor.execute(repository=repository, spec=spec)
