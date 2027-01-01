"""The website crew on the code builder: one pipeline, the crew as its first stage (the owner, 2026-12-14: "the design crew
must be in EVERY build ... Unify the routes into ONE route, done properly. High level"; the chief architect's Option C,
PR 1).

Before this module the art director worked only on the section-library route (site_content.install, ROUTE). A build the
library cannot hold -- an app: stored reservations, forms, a language switch (the owner's brief bld_85c75f5d goes
`legacy | not_content_only`) -- went to the code builder, and the crew never saw it. Here the same director writes the
same kind of brief for that build, on the `code` profile of design_brief, and the brief drives the code builder:

  1. the art director's ONE call (+ at most one correction) on the `architecture` stage, through the build's routed gateway
     (CrewSpecArchitect.create_spec, before the architect writes the spec);
  2. the brief is validated (design_brief.validate, profile CODE); a brief still invalid after its correction raises
     DesignBriefInvalid ('site_content_invalid'): the build fails with the reason, never a fall back to the old contract;
  3. the brief is locked as a design contract (design_brief.compile_contract) and the G-APPLE gate is re-locked to it
     (g_apple.relock: the core's contract, the gate, and the ContractArchitect that writes DESIGN-CONTRACT into the spec);
  4. the contract rules block the build prompt carries (g_apple.install appended the Design line's contract) is replaced by
     the brief's, so the architect never reads two contracts;
  5. the spec carries the brief as the non-mandatory requirement DESIGN-BRIEF-CODE (REQUIREMENT, the code crew's own id: the
     content route's brief is agents.BRIEF_REQUIREMENT, DESIGN-BRIEF, and is never read here): the generator
     reads the idea, the screens' jobs, the voice and the palette; a build resumed from its checkpoint restores the brief
     from that spec (resume()) and asks the director NOTHING.

The architect's own instructions (autonomous_agents._ARCHITECT_SYSTEM) are not touched: the brief travels as spec data.

Scope (decided 2026-12-14, the owner's account alone): OMNI_SITE_CREW_CODE = off | owner (default off; any other value
raises) AND site_content.crew_on (OMNI_SITE_CREW=owner and pricing.owner_account). With the flag off the build is
byte-identical to one without this module. A game has no web design contract (g_apple.install applicable=False) and gets
no crew. A raw request (no approved brief) has nothing to direct: said in the evidence, no call made.
"""
from __future__ import annotations

import json
import logging
import re

from . import design_brief as DB

BUILDER = 'code'
# The code crew's brief in the spec. Its own id, not the content route's DESIGN-BRIEF (agents.BRIEF_REQUIREMENT): a resume
# restores only a brief this crew wrote, never validates a content-route brief against the code profile (review B1).
REQUIREMENT = 'DESIGN-BRIEF-CODE'
# The engine's pictures (site_art.EngineArt), as the writer reads them: non-mandatory, beside the brief (brief /2 only).
ASSETS_REQUIREMENT = 'SITE-ASSETS'
NOT_READ = ('מנוע האתרים לא מוגדר במלואו: הבקשה אושרה בלי קריאת האתר (OMNI_SITE_FULL_PAGE לא זהה בשרת המאשר ובשרת הבונה), '
            'ולכן לא ברור אם ביקשתם אתר בלי תמונות. הבנייה נעצרה; אשרו את הבקשה מחדש')
NO_ENGINE_PICTURES = 'מנוע האתרים לא מוגדר במלואו: יוצר התמונות לא הותקן לבנייה הזאת (OMNI_SITE_ART או מזהה הבנייה), ולכן היא נעצרה'
_LOG = logging.getLogger(__name__)
_SCREENS = re.compile(r'(?m)^Screens: (.+)$')
_STYLE = re.compile(r'(?m)^Design: style ([\w-]+);')


def approved_block(prompt: str) -> str:
    from ..g_apple import BRIEF_MARK
    parts = (prompt or '').rsplit(BRIEF_MARK, 1)
    return parts[1] if len(parts) == 2 else ''


def screens(prompt: str) -> list[str] | None:
    """The approved brief's screens, in its order (its Screens line split on ';'); None when it has no Screens line."""
    m = _SCREENS.search(approved_block(prompt))
    if not m:
        return None
    out: list[str] = []
    for name in m.group(1).split(';'):
        name = ' '.join(name.split()).strip(' .')
        if name and name not in out:
            out.append(name)
    return out or None


def customer_screens(prompt: str) -> list[str] | None:
    """For the engine's brief /2: the screens only when they are the customer's. A list the platform chose for them (its default
    sentence, or screens they delegated) names no section; the director plans them (docs/design/site-engine.md section 5)."""
    from ..discovery import _website_screens
    from .full_page import screens_delegated
    out = screens(prompt)
    default = [' '.join(x.split()).strip(' .') for x in _website_screens('').split(';')]
    return None if out is None or out == default or screens_delegated(prompt) else out


def table_contract(prompt: str) -> tuple[dict, str, str, str]:
    """(contract, source, palette, palette_category) the content route's table would lock for this brief
    (site_content.render.render_contract over the business category's catalogue palette): read only to know which colours
    the customer stated (agents._stated_colours), never to build with."""
    from .. import vertical_palettes as VP
    from . import facts as Fx
    from .render import render_contract
    who = VP.identify(Fx.request_text(prompt))
    palette, colours = VP.palette_for(who['palette_category'])
    contract, source = render_contract(prompt, colours, variants=VP.variants_for(palette))
    return contract, source, palette, who['palette_category']


def stated_colours(prompt: str) -> dict:
    """{palette role: colour} the customer stated, locked as on the content route (agents._stated_colours, the same
    function): a whole stated palette keeps its primary, page and text as the contract uses them, a partial one the roles its
    colour answer decided."""
    from types import SimpleNamespace
    from .agents import _stated_colours
    contract, source, palette, category = table_contract(prompt)
    return _stated_colours(SimpleNamespace(contract=contract, contract_source=source, palette=palette,
                                           palette_category=category, prompt=prompt))


def palette_source(prompt: str) -> str:
    """Who chose the colours of the approved Design line: 'customer', 'logo' (the kit's own colours, brand_logo.palette.colours_clause) or
    'platform' (vertical_palettes.design_colours). A line that says none of them is read as the customer's: nothing of his is lost."""
    line = next((x for x in approved_block(prompt).split('\n') if x.startswith('Design: ')), '')
    if 'requested colour description' in line:
        return 'customer'
    if 'taken from the logo)' in line:
        return 'logo'
    return 'platform' if 'the customer stated no colour' in line else 'customer'


def engine_locked(prompt: str) -> dict:
    """The colours a free page keeps: only what the customer stated. Root cause (2027-01-01): the Design line writes four colours also when
    148AI chose them, stated_colours() reads any four as stated, and the director was ordered to keep the platform's own guess."""
    return stated_colours(prompt) if palette_source(prompt) == 'customer' else {}


def starting_point(contract: dict | None, prompt: str) -> dict:
    """The Design line's colours and fonts as the director's starting point (a guess to leave, never the answer)."""
    if contract is None:
        contract = table_contract(prompt)[0]
    t = contract['tokens']
    m = _STYLE.search(approved_block(prompt))
    return {'palette': {'primary': t['--color-primary'], 'accent': contract['dropped']['accent'],
                        'background': t['--color-bg'], 'ink': t['--color-text']},
            'direction': m.group(1) if m else None,
            'fonts': {'display': t['--font-display'], 'body': t['--font-family']}}


def _script(prompt: str) -> str:
    from .. import typography as T
    from ..page_locale import rtl_language
    return T.script_for_language(rtl_language(prompt) or 'en')


def functions_of(sheet) -> list[str]:
    """The platform's abilities a component may bind (brief /2): ids, never the designer's to invent (docs/design/site-engine.md section 2)."""
    return (['contact_whatsapp'] if sheet.whatsapp else []) + (['call'] if sheet.phones else []) + ['legal_page']


def _site_pages(core) -> tuple:
    """The pages of a free design site of several pages (full_page.install ran first); () for every other build."""
    state = getattr(core, '__dict__', {}).get('full_page')
    return tuple(tuple(p) for p in (state.canon.get('pages') or ())) if state is not None else ()


def readers_view(brief: dict) -> dict:
    """core.site_brief as the crew's reviewer reads it: a /2 brief keeps its pages and also lists their screens as `sections`
    [{key, goal}], the /1 shape the reviewer judges screen goals by. Any other brief is itself."""
    if brief.get('schema') != DB.SCHEMA2:
        return brief
    return {**brief, 'sections': [{'key': s['name'], 'goal': s['job']} for s in DB.site_sections(brief)]}


class CrewSpecArchitect:
    """Wraps the code builder's architect: the art director writes the brief before the spec is written, the gate is
    re-locked to the brief's contract, the prompt's contract block is the brief's, and the spec carries the brief."""

    def __init__(self, inner, core, director):
        self._inner, self.core, self.director = inner, core, director
        self.applied = None             # (brief, contract, the contract it replaced): the director is asked once per build

    def __getattr__(self, item):
        return getattr(self._inner, item)

    def create_spec(self, prompt, *args, **kwargs):
        from ..g_apple import contract as GC
        if self.applied is None:
            self.applied = self._direct()
        brief, contract, before = self.applied
        if before is not None:
            old_block = GC.rules(before)
            replaced = old_block in prompt
            prompt = prompt.replace(old_block, GC.rules(contract))
            self.core.site_crew_code['replaced']['rules_block'] = replaced
            if not replaced:
                _LOG.warning('SITE_CREW_CODE_RULES_BLOCK_NOT_FOUND contract=%s: the prompt carries no block to replace',
                             before['fingerprint'])
        spec = self._inner.create_spec(prompt, *args, **kwargs)
        spec = with_brief(spec, brief, REQUIREMENT)
        art = getattr(self.core, 'site_engine_art', None)
        if art is not None and brief.get('schema') == DB.SCHEMA2:
            spec = with_requirement(spec, ASSETS_REQUIREMENT, art.writer_text())
        return spec

    def _direct(self) -> tuple:
        """The director's brief, validated, locked as the contract and the gate re-locked to it: (brief, contract, the
        contract it replaced or None). A refused brief raises DesignBriefInvalid; a brief whose contract cannot be locked raises
        SiteRenderDefect (the platform's defect). Neither falls back to the Design line's contract."""
        from ..g_apple import contract as GC
        from .agents import SiteRenderDefect
        from .art_director import DesignBriefInvalid, build_code_payload, build_site_payload
        from . import facts as Fx
        core, director = self.core, self.director
        record = core.site_crew_code
        approved = core.site_crew_prompt                       # the approved request (the build prompt carries more)
        before = getattr(core, 'design_contract', None)
        try:                                  # what the director reads; a brief the platform cannot read stops loudly
            sheet = Fx.fact_sheet(approved)
            script = _script(approved)
            fixed = (screens if getattr(core, 'site_engine_art', None) is None else customer_screens)(approved)
            engine = getattr(core, 'site_engine_art', None) is not None
            locked = (engine_locked if engine else stated_colours)(approved)
            start = starting_point(before, approved)
        except Exception as exc:
            record.update(status='failed', calls=director.calls, defect=f'{type(exc).__name__}: {exc}'[:500])
            raise SiteRenderDefect(f'the approved brief cannot be read for the art director: {exc}') from exc
        offered = {name: 'required' for name in fixed} if fixed else None
        art = getattr(core, 'site_engine_art', None)         # the engine's pictures (site_art.EngineArt); None: the brief /1, as ever
        plan = getattr(getattr(core, 'site_route', None), 'reading', None)
        if art is None and plan is not None and plan.get('mechanism') == 'free_page':
            # approved for the engine, and no picture maker was installed (no build id, or the pictures are switched off): never a page without them
            record.update(status='failed', calls=director.calls, defect=NO_ENGINE_PICTURES)
            from .reading import SiteEngineNotConfigured
            raise SiteEngineNotConfigured(NO_ENGINE_PICTURES)
        if art is not None and plan is None and art.bounds()['no_pictures']:
            # the worker builds with the engine, the request was approved without the site reading (OMNI_SITE_FULL_PAGE is not the
            # same on the API host), and the words alone would leave the page without pictures: refused, he approves it again
            record.update(status='failed', calls=director.calls, defect=NOT_READ)
            from .reading import SiteEngineNotConfigured
            raise SiteEngineNotConfigured(NOT_READ)

        def check(candidate, composed=True):
            if art is not None:
                return DB.validate_site(candidate, sheet=sheet, offered=offered, script=script, fixed_order=fixed, locked=locked,
                                        functions=functions_of(sheet), language=director.language, site_pages=_site_pages(core),
                                        composed=composed, **art.bounds())
            return DB.validate(candidate, sheet=sheet, offered=offered, script=script, fixed_order=fixed, locked=locked,
                               profile=DB.CODE, language=director.language)
        record.update(locked_colours=locked, screens=fixed, rounds=director.rounds)
        kept = None
        if art is not None:
            director.site_engine()
            record['schema'] = DB.SCHEMA2
            payload = build_site_payload(sheet, start=start, locked=locked, script=script, screens=fixed, functions=functions_of(sheet),
                                         palette_source=palette_source(approved), **art.bounds())
            record['palette_source'] = palette_source(approved)
            if _site_pages(core):          # one brief for the whole site: its pages are the approved ones
                from . import free_pages
                director.site_pages(_site_pages(core))
                payload = free_pages.director_payload(payload, _site_pages(core))
            kept = art.stored_brief()                # a restarted worker: the brief it kept before its first picture, never asked again
            if kept is not None:
                problems = check(kept, composed=False)
                if problems:
                    record.update(status='failed', calls=director.calls, problems=problems)
                    raise SiteRenderDefect(f'the design brief kept for this build no longer validates: {problems[:3]}')
                record['brief_reused'] = True
        else:
            payload = build_code_payload(sheet, start=start, locked=locked, script=script, screens=fixed)
        try:
            brief = kept if kept is not None else director.direct(payload, check=check, approved=approved)
        except Exception as exc:              # a refused brief, or the gateway's own error: the calls made are recorded
            record.update(status='failed', calls=director.calls,
                          **({'problems': exc.problems} if isinstance(exc, DesignBriefInvalid) else {'error': type(exc).__name__}))
            _LOG.error('SITE_CREW_CODE_FAILED calls=%s %s: %s', director.calls, type(exc).__name__, str(exc)[:300])
            raise
        try:
            contract, source = DB.compile_contract(brief, approved)
        except GC.ContractError as exc:
            record.update(status='failed', calls=director.calls, brief=brief, defect=str(exc)[:500])
            raise SiteRenderDefect(f'the design brief cannot be locked as a contract: {exc}') from exc
        skipped = None if getattr(core, 'design_contract_carried', False) and before is not None else NOT_CARRIED
        relocked = False if skipped else relock_gate(core, contract, source)
        core.site_brief = brief
        core.site_brief = readers_view(core.site_brief)      # a /2 brief also lists its screens for the reviewer
        record.update(status='applied', calls=director.calls, brief=brief, fingerprint=DB.fingerprint(brief),
                      contract=contract['fingerprint'], gate_relocked=relocked,
                      replaced={'contract': before['fingerprint'] if before else None, 'rules_block': False},
                      **({'language_source': director.language_source} if director.language else {}),
                      **({'composition_left_out': director.left_out} if director.left_out else {}),
                      **({'relock_skipped': skipped} if skipped else {}))
        if skipped:
            _LOG.warning('SITE_CREW_CODE_RELOCK_SKIPPED contract=%s: %s', contract['fingerprint'], skipped)
        _LOG.info('SITE_CREW builder=code brief=%s contract=%s relocked=%s', record['fingerprint'], contract['fingerprint'],
                  relocked)
        if art is not None:
            if kept is None:
                art.keep_brief(brief)                # kept BEFORE any picture is asked: a restarted worker draws the same plan under the same keys
            art.make(brief)                          # after the brief and before the writer: no picture before the brief, a failed must stops here
        return brief, contract, before


NOT_CARRIED = ('no design contract was carried into the spec on this build (g_apple locked none, or no architect carried '
               'it): the gate is not re-locked, so it never judges tokens the generator was not given')


def relock_gate(core, contract: dict, source: str) -> bool:
    """g_apple.relock, the one place the contract changes (named here so a test can see it was not called)."""
    from ..g_apple import relock
    return relock(core, contract, source)


def with_requirement(spec, requirement_id: str, text: str):
    """The spec with one more non-mandatory requirement; as it is when it already has that id or there is nothing to say."""
    from ..product_spec import ProductSpec
    data = spec.to_dict()
    if not text or any(r['id'] == requirement_id for r in data['requirements']):
        return spec
    data['requirements'].append({'id': requirement_id, 'kind': 'quality', 'mandatory': False, 'text': text})
    return ProductSpec.from_dict(data)


def with_brief(spec, brief: dict, requirement_id: str):
    """The spec with the brief as a non-mandatory requirement (the content route's own shape: agents.ContentSpecArchitect)."""
    from ..product_spec import ProductSpec
    data = spec.to_dict()
    if any(r['id'] == requirement_id for r in data['requirements']):
        return spec
    data['requirements'].append({'id': requirement_id, 'kind': 'quality', 'mandatory': False,
                                 'text': 'The art director\'s design brief this product is built from (JSON):\n'
                                         + json.dumps(brief, ensure_ascii=False, sort_keys=True)})
    return ProductSpec.from_dict(data)


def install(engine, *, prompt: str, gateway) -> bool:
    """On a code-builder (legacy) web build of the owner's account with the flag on: wrap the architect. Called by
    site_content.install right after components_factory(), so every wrapper installed after it (outline, facts, gate rules,
    app states, approved criteria, the design contract) wraps this one. Returns whether it was installed; a raw request is
    recorded as not run, with its reason."""
    from ..attempt_ledger import TaskTaggedGateway
    from ..g_apple import BRIEF_MARK
    from . import design_language_mode
    from .art_director import ArtDirector
    core = getattr(engine, 'core', engine)
    core.site_crew_code = record = {'builder': BUILDER, 'schema': DB.SCHEMA}
    if BRIEF_MARK not in (prompt or ''):
        record.update(status='not_run', reason='a raw request: no approved brief to direct')
        _LOG.warning('SITE_CREW_CODE_NOT_RUN a raw request has no approved brief')
        return False
    director = ArtDirector(TaskTaggedGateway(gateway, 'architecture'), profile=DB.CODE)
    director.language = design_language_mode() == 'owner'
    core.site_crew_prompt = prompt
    core.site_crew_director = director
    holders = [core] if engine is core else [core, engine]
    for holder in holders:
        holder.architect = CrewSpecArchitect(holder.architect, core, director)
    record['status'] = 'installed'
    _LOG.info('SITE_CREW_CODE_INSTALLED builder=code')
    return True


def resume(engine, spec, *, prompt: str | None = None) -> bool:
    """A build resumed from its checkpoint skips the architect: the brief the stored spec carries is applied again -- its
    contract re-locked on the gate when the spec carries that contract -- and the director is asked NOTHING (a second brief
    would make the spec name one contract and the page another). The spec decides, not this run's flags: a spec written
    with the brief is restored even when the crew is not installed on this run (the flag turned off in between); `prompt`
    is then the approved request the worker installed from. Returns whether a brief was restored. Nothing happens when the
    spec carries no brief and the crew is not installed."""
    from ..g_apple import BRIEF_MARK
    from ..g_apple import contract as GC
    from .agents import SiteRenderDefect
    core = getattr(engine, 'core', engine)
    record = getattr(core, 'site_crew_code', None)
    director = getattr(core, 'site_crew_director', None)
    installed = isinstance(record, dict) and director is not None
    calls = director.calls if director is not None else 0
    texts = [r.text for r in (getattr(spec, 'requirements', None) or ()) if r.id == REQUIREMENT]
    if not texts:
        if not installed:
            return False
        current = getattr(core, 'design_contract', None)
        record.update(status='resumed_without_brief', calls=calls, restored_from_spec=False,
                      note='the stored spec carries no design brief (it was written before the crew ran on this build): '
                           'the director is not asked, and the gate keeps the contract this run locked from the Design '
                           f"line ({current['fingerprint'] if current else 'none'})")
        _LOG.warning('SITE_CREW_CODE_RESUMED_WITHOUT_BRIEF')
        return False
    approved = getattr(core, 'site_crew_prompt', None) or prompt
    if not installed:
        core.site_crew_code = record = {'builder': BUILDER, 'schema': DB.SCHEMA, 'installed': False,
                                        'note': 'the crew is not installed on this run; the brief the stored spec '
                                                'carries is restored all the same: the spec names its contract'}
    if not approved or BRIEF_MARK not in approved:
        record.update(status='failed', restored_from_spec=True, calls=calls,
                      defect='the stored spec carries a design brief, but this run has no approved brief to check it against')
        raise SiteRenderDefect('the design brief stored in the spec cannot be checked: this run has no approved brief')
    try:
        stored = json.loads(texts[0].split('\n', 1)[1])
        if not isinstance(stored, dict):
            raise ValueError(f'a {type(stored).__name__}, not a brief')
    except (IndexError, ValueError) as exc:
        record.update(status='failed', restored_from_spec=True, calls=calls, defect=f'{type(exc).__name__}: {exc}'[:500])
        raise SiteRenderDefect(f'the design brief stored in the spec cannot be read: {exc}') from exc
    from . import facts as Fx
    engine_brief = stored.get('schema') == DB.SCHEMA2
    fixed = (customer_screens if engine_brief else screens)(approved)
    offered = {n: 'required' for n in fixed} if fixed else None
    sheet = Fx.fact_sheet(approved)
    if engine_brief:           # its plan was judged when it was written; what the site lacks may read differently on the second run
        problems = DB.validate_site(stored, sheet=sheet, offered=offered, script=_script(approved), fixed_order=fixed,
                                    locked=engine_locked(approved), functions=functions_of(sheet), min_pictures=0, need_logo=False,
                                    need_hero=False, language=True, site_pages=_site_pages(core))
    else:
        problems = DB.validate(stored, sheet=sheet, offered=offered, script=_script(approved), fixed_order=fixed,
                               locked=stated_colours(approved), profile=DB.CODE,
                           language=True)
    if problems:
        record.update(status='failed', problems=problems, restored_from_spec=True, calls=calls)
        raise SiteRenderDefect(f'the design brief stored in the spec no longer validates: {problems[:3]}')
    try:
        contract, source = DB.compile_contract(stored, approved)
    except GC.ContractError as exc:
        record.update(status='failed', restored_from_spec=True, calls=calls, defect=str(exc)[:500])
        raise SiteRenderDefect(f'the design brief stored in the spec cannot be locked as a contract: {exc}') from exc
    named = [r.text for r in spec.requirements if r.id == 'DESIGN-CONTRACT']
    if named and named[0] != GC.rules(contract):
        record.update(status='failed', restored_from_spec=True, calls=calls,
                      defect=f"the stored spec names another design contract than its brief's {contract['fingerprint']}")
        raise SiteRenderDefect(f"the stored spec names another design contract than its brief's {contract['fingerprint']}")
    skipped = None if named else 'the stored spec carries no design contract: the gate is not re-locked to tokens the ' \
                                 'generator was not given'
    relocked = False if skipped else relock_gate(core, contract, source)
    core.site_brief = stored
    core.site_brief = readers_view(core.site_brief)
    art = getattr(core, 'site_engine_art', None)
    if engine_brief and art is None:     # the build that stopped had pictures: going on without the maker would deliver a page without them
        record.update(status='failed', calls=calls, defect=NO_ENGINE_PICTURES, restored_from_spec=True)
        from .reading import SiteEngineNotConfigured
        raise SiteEngineNotConfigured(NO_ENGINE_PICTURES)
    if engine_brief:
        art.restore(stored)          # the pictures the build already paid for, read and placed again; none is asked
    record.update(status='applied', restored_from_spec=True, calls=calls, brief=stored,
                  fingerprint=DB.fingerprint(stored), contract=contract['fingerprint'], gate_relocked=relocked,
                  **({'relock_skipped': skipped} if skipped else {}))
    _LOG.info('SITE_CREW builder=code restored brief=%s contract=%s relocked=%s', record['fingerprint'],
              contract['fingerprint'], relocked)
    return True


def report(core) -> dict | None:
    """The evidence (site_route.crew on a code-builder build): None when the crew was not installed on this build."""
    record = getattr(core, 'site_crew_code', None)
    if not isinstance(record, dict):
        return None
    director = getattr(core, 'site_crew_director', None)
    out = dict(record)
    if director is not None:
        out['calls'] = director.calls
        out['usage'] = list(director.usage)
    return out
