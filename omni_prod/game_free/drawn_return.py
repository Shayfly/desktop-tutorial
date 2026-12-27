"""A world or a character that a game with Google's pictures still draws with code goes back to the developer ONCE, after the game passed every check (OMNI_GAME_DRAWN_RETURN, the
owner's account, off by default). What is seen as drawn is measured in a play of its own (drawn.py): the checks of the build and what they measure stay as they are.

  * The return is the picture reviewer's own road (picture_returns._one_return: the repairer, the guards of a repair round, the whole chain, _not_a_gain). Only what is looked at
    differs: a measure instead of a model's look, so what is paid is the repair's answer (asked once more when the checker refuses it).
  * ONE return, only when the build has a repair round left, and only for something the game HAS a picture for: no picture is bought here (state.picture_return).
  * A fighter of shapes beside a hero that is a picture is only RECORDED, with the role whose picture was never drawn (would_return in the evidence).
  * Only what the measure is SURE of is sent back. What it found and cannot name is written in the evidence, and such a game is never said to be clean.
  * A revision is taken only when it passed everything and a returned finding is gone and none was added. Otherwise the version that passed is delivered.
  * It never stops a build. What is still drawn with code when it is delivered is said to the customer (game_lines.drawn_lines) and kept in the evidence; so is a play that could not be measured."""
from __future__ import annotations

import dataclasses
import json
import re
import tempfile
from pathlib import Path

from .. import game_lines
from . import drawn as D
from . import picture_returns as X

ACCEPTANCE_ID = 'GAME-DRAWN'
PICTURE = 'computer'
CLEAN = 'in this play no world and no character drawn with code was seen (what the measure cannot see is listed in drawn.py)'
UNSURE = 'something is drawn with code and the measure cannot tell what it is: nothing is sent back for a repair'
MIN_SECONDS_TO_LOOK = 300          # one measure takes up to 150 s in the sandbox; a finished game is not put at risk for it
CROWD = 4                          # with more figures than this on the screen their number says nothing about one of them: the repair is taken, and the evidence says not_sure
PAINTS = re.compile(r'\.(?:fill|stroke|fillRect|strokeRect|arc|ellipse|lineTo|rect|roundRect|rrect|circle)\s*\(')


def _part(w: dict) -> str:
    if w['x1'] - w['x0'] >= .7 and w['y1'] - w['y0'] >= .7:
        return 'the whole background'
    if w['y0'] >= .4:
        return 'the lower part of the screen (a floor, a pitch, a road)'
    return 'the upper part of the screen (a sky, a wall, a stand)' if w['y1'] <= .6 else 'a large part of the screen'


def findings(seen: dict, pictures: dict) -> list[dict]:
    """The measure of drawn.py as findings, each with whether the game has a picture for it (`pictures`: builder.art_paths of the repository)."""
    out, stages, roles = [], len(pictures['stages']), sorted(pictures['sprites'])
    world, c = (seen[k] if seen.get(k) and seen[k]['sure'] else None for k in ('world', 'character'))
    if world or set(seen.get('scenery') or ()) - {'block'}:          # a block alone may be a piece of a puzzle
        what = f"{_part(world)}, {world['share']:.0%} of the screen" if world else 'scenery'
        names = (' (with Studio.art.' + ', Studio.art.'.join(seen['scenery']) + ')') if seen.get('scenery') else ''
        out.append({'kind': 'world', 'returnable': stages > 0, 'problem': f"the game's own code draws {what}{names} while the pictures of this game are Google's. "
                    + (f'The world is the picture: draw Studio.art.backdrop(c, g, g.stage(i)) first (i is 0 to {stages - 1}) and paint nothing of the world over it. The ground, the pitch and the sky are IN '
                       'that picture: use g.groundY for where its floor is, and delete the code that fills them.' if stages else 'The game has no background picture.')})
    if c:
        have = (['g.hero()'] if pictures['hero'] else []) + roles
        out.append({'kind': 'character', 'returnable': bool(have), 'problem': f"the game's own code draws {'a character with Studio.art.character' if c['library'] else 'a character or an object out of shapes'} "
                    f"({c['shapes']} shapes, {c['tall']:.0%} of the screen's height). " + (f"Draw it with g.drawSprite and a role that has a picture ({', '.join(have[:12])}), and delete the code that draws the shapes."
                                                                                        if have else 'The game has no picture of a character.')})
    return [dict(f, picture=PICTURE, certainty='sure') for f in out]


def left_over(before: dict, after: dict) -> set:
    """The kinds that were sure before and of which something nobody can name is left in the same place: a floor that became thin or dark, a character that became one shape. A sword or a dialog that stood
    beside them all along is none of that. Known limits, a good repair that is refused: with up to
    CROWD figures, another upright thing came for the one that is gone; more than half of the old floor's place is taken by other things that touch each other. A floor cut to less than
    WORLD_SHARE of the screen (drawn.py) is not seen at all."""
    out, w, was = set(), after.get('world'), before.get('world')
    if w and was and not w['sure']:
        inside = max(0, min(w['x1'], was['x1']) - max(w['x0'], was['x0'])) * max(0, min(w['y1'], was['y1']) - max(w['y0'], was['y0']))
        if inside >= 0.5 * (was['x1'] - was['x0']) * (was['y1'] - was['y0']):
            out.add('world')
    c, had = after.get('character'), before.get('character')
    if had and (c and not c['sure'] and had['count'] <= CROWD and c['count'] >= had['count'] or had['count'] <= CROWD and after.get('single') and not before.get('single')):
        out.add('character')
    return out


def thinner(before: dict, after: dict) -> bool:
    """A floor or a sky that was sent back and came back much smaller: the same strip at the same edge, and no bar (letters on it, or painted over the characters). The version is better and is taken, and the customer is told that it is still code."""
    w, was = after.get('world'), before.get('world')
    return bool(w and was and not w.get('bar') and w['x0'] <= .05 and w['x1'] >= .95 and w['y0'] >= was['y0'] - .02 and w['y1'] <= was['y1'] + .02
                and (w['y0'] <= .05 and was['y0'] <= .05 or w['y1'] >= .95 and was['y1'] >= .95))


def would_return(seen: dict) -> list[dict]:
    """NOTHING MAY ACT ON THIS RECORD while one case is open: a boss who comes later than the play is recorded wrongly when something else of a man's size moves meanwhile
    (test_known_wrong_a_boss_who_comes_later_while_something_else_moves). Close that case first, and only then turn it into a repair.

    RECORDED ONLY: the figure of shapes beside the hero that would be sent back, and the roles whose picture was never drawn while it was there. No repair, no money, no word to the customer: it is
    here so that false alarms can be counted on real builds before anybody decides to send it back."""
    b, roles = seen.get('beside'), seen.get('never_drawn') or []
    return [{'kind': 'character', 'picture': PICTURE, 'roles': list(roles), 'seconds': b['seconds'], 'looks': b['looks'], 'tall': b['tall'], 'moved': b['moved'], 'sent_back': False}] if b and b['moves'] and roles else []


def not_sure(seen: dict) -> list[dict]:
    """What the measure sees and cannot name. Never sent back; it is in the evidence, and a game that has it is not said to be clean."""
    one, out = seen.get('single'), []
    w, c = seen.get('world'), seen.get('character')
    if w and not w['sure']:
        out.append({'kind': 'world', 'picture': PICTURE, 'note': f"{w['share']:.0%} of the screen is drawn with code in one piece: it may be a part of the world and it may be a board, a panel or an effect. Look at the game."})
    if c and not c['sure']:
        out.append({'kind': 'character', 'picture': PICTURE, 'note': f"{c['shapes']} shapes that touch, {c['tall']:.0%} of the screen's height, are drawn with code: they may be a character and they may be an object, a button or an effect. Look at the game."})
    if 'block' in (seen.get('scenery') or ()) and len(seen['scenery']) == 1:
        out.append({'kind': 'world', 'picture': PICTURE, 'note': 'blocks are drawn with Studio.art.block: they may be the ground and they may be pieces of a puzzle. Look at the game.'})
    return out + ([{'kind': 'character', 'picture': PICTURE, 'note': f"one shape of {one['tall']:.0%} of the screen's height is drawn with code as one "
             f"{'drawing made off the screen' if one.get('off_screen') else 'path'}: it may be a character and it may be an object, the measure cannot tell. Look at the game."}] if one else [])


def failures_for(verdict: dict) -> list:
    from ..autonomous_core import AcceptanceFailure
    return [AcceptanceFailure(ACCEPTANCE_ID, f"{f['problem']} Fix only this and keep the rules, the levels and the controls. Name no new sprite.", '') for f in verdict['findings']]


class DrawnReturn(X.PictureReturns):
    failures_for = staticmethod(failures_for)
    measure = staticmethod(D.measure_dir)          # a test puts its own here

    def __init__(self, gateway, stage):
        super().__init__(gateway, stage)
        self.shipped = self.clock = None           # the version the last look that was kept is of; the build's clock
        self.kinds: list[str] = []                 # what the version that ships still draws with code
        self.record = {'status': 'installed', 'flag': 'owner', 'max_returns': 1, 'looks': [], 'returns': [], 'result': 'unchanged'}

    # ---- the measure
    def _play(self, repo: dict) -> dict:
        from . import builder as B
        files = {p: c for p, c in repo.items() if p == B.PAGE_FILE or p.startswith('assets/')}
        sandbox = self.stage._sandbox
        if sandbox is not None:
            from ..browser_probe import BROWSER_PROFILE
            from ..sandbox_script import staged_script
            staged, argv = staged_script(files, 'free_game_drawn', D.sandbox_script())
            done = sandbox._run(staged, argv, 'free-game-drawn', profile=BROWSER_PROFILE)
            return D.parse(str(done.get('stdout', ''))) or {'status': 'NOT_RUN', 'reason': f"the sandbox returned no measure (exit {done.get('returncode')})"}
        from ..repository_assets import decode
        with tempfile.TemporaryDirectory() as d:
            for name, text in files.items():
                (Path(d) / name).parent.mkdir(parents=True, exist_ok=True)
                (Path(d) / name).write_bytes(text.encode('utf-8') if name == B.PAGE_FILE else decode(name, text))
            return self.measure(d)

    def _look(self, sha: str, purpose: str, repo: dict | None = None) -> dict:
        from . import builder as B
        repo = self.stage_repo if repo is None else repo
        left = self.clock() if callable(self.clock) else None
        try:
            seen = self._play(repo) if left is not None and left >= MIN_SECONDS_TO_LOOK else \
                {'status': 'NOT_RUN', 'reason': f'the build has {left if left is None else int(left)} s left, under the {MIN_SECONDS_TO_LOOK} s a look may take'}
        except Exception as exc:        # noqa: BLE001 -- information about a game that passed
            from ..verification_verdict import reraise_control
            if not isinstance(exc, X._tolerated()):
                reraise_control(exc)
            seen = {'status': 'NOT_RUN', 'reason': X.R._redacted(f'{type(exc).__name__}: {exc}')[:300]}
        ok = seen.get('status') == 'measured'
        look = {'status': 'REVIEWED' if ok else 'NOT_RUN', 'reason': str(seen.get('reason') or ''), 'findings': findings(seen, B.art_paths(repo)) if ok else [], 'not_sure': not_sure(seen) if ok else []}
        self.record['looks'].append({'purpose': purpose, 'repository_sha256': sha, 'measure': seen, 'not_sure': look['not_sure'], 'would_return': would_return(seen) if ok else []})
        return look

    def _return(self, core, spec, repo, verdict, result):
        passed, candidate, report = super()._return(core, spec, repo, verdict, result)
        self.stage_repo, self.returned_from = candidate if passed else repo, repo        # what the look after it is of, and the version before it
        return passed, candidate, report

    def _look_is_not_a_gain(self, look: dict, agreed: list, known: list, entry: dict) -> str:
        if look['status'] != 'REVIEWED':
            return f"the revision could not be measured: {look['reason']}"
        now, before = {f['kind'] for f in look['findings']}, {f['kind'] for f in known}
        # a character that became one shape nobody can name, or a world that only became smaller or darker, was not repaired
        doubt = left_over(self.record['looks'][0]['measure'], self.record['looks'][-1]['measure'])
        entry['fixed'] = [f['kind'] for f in agreed if f['kind'] not in now | doubt]
        new = now - before
        if new == {'character'} and 'world' in entry['fixed'] and self._paints(self.stage_repo) < self._paints(self.returned_from):
            entry['uncovered'], new = sorted(new), set()          # less is drawn than before: it was there, joined to what is gone. It is said to the customer
        if new:
            return 'the revision draws something new with code: ' + ', '.join(sorted(new))
        return '' if entry['fixed'] else 'what was returned is still drawn with code'

    @staticmethod
    def _paints(repo: dict) -> int:
        from . import builder as B
        return len(PAINTS.findall(repo[B.CODE_FILE]))

    # ---- the stage
    def _report_only(self, result, why: str):
        self.record.update(status='not_run', reason=why)
        return result

    def run(self, core, result, *, resumed_stage: str | None, recovered: bool = False):
        self.clock = getattr(core, 'time_left', None)
        out = super().run(core, result, resumed_stage=resumed_stage, recovered=recovered)
        # the return was a repair round of the build: the picture reviewer that comes after it numbers its own rounds from here
        return dataclasses.replace(out, repair_rounds=int(out.repair_rounds or 0) + len(self.record['returns'])) if self.record['returns'] else out

    def _versions(self, core, result, repo: dict, report):
        self.stage_repo = repo
        look = self._look(X.CR._sha(repo), 'first')
        if look['status'] != 'REVIEWED':
            self.record.update(status='stopped', reason=f"the play could not be measured: {look['reason']}")
            return
        self._keep(look)
        back = [f for f in look['findings'] if f['returnable']]
        why = ('' if back else UNSURE if not look['findings'] and look['not_sure'] else CLEAN if not look['findings'] else 'the game has no picture for what it draws with code') or \
              ('the build used all its repair rounds' if int(result.repair_rounds or 0) >= int(core.max_repair_rounds) else '') or self._no_time(core)
        if why:
            self.record.update(status='stopped' if look['findings'] else 'not_sure' if look['not_sure'] else 'passed', reason=why)
            return
        self._developer_has(repo)
        self.record['status'] = 'revision_rejected'
        adopted = self._one_return(core, result, repo, back, look['findings'], self._measures())
        if adopted:
            self._keep(adopted[2])
            self.kinds += [f['kind'] for f in back if f['kind'] not in (*self.record['returns'][-1]['fixed'], *self.kinds)]          # returned, and now something nobody can name: still code
            if 'world' not in self.kinds and any(f['kind'] == 'world' for f in back) and thinner(self.record['looks'][0]['measure'], self.record['looks'][-1]['measure']):
                self.kinds.append('world')
            self.record['status'] = 'partly_repaired' if self.kinds else 'repaired_not_sure' if adopted[2]['not_sure'] else 'repaired'
            yield adopted[0], adopted[1]

    def _developer_has(self, repo: dict) -> None:
        """The developer is handed the version that ships: the state keeps the code of its last ANSWER, which the engine may have thrown away."""
        from . import builder as B
        state, notes = self.stage.state, json.loads(repo[B.NOTES_FILE])
        state.code, state.title, state.lang, state.notes, state.rejection = repo[B.CODE_FILE], notes['title'], notes['lang'], notes['design_notes'], None

    def _keep(self, look: dict) -> None:
        self.kinds = [f['kind'] for f in look['findings']]
        self.shipped = X.CR._sha(self.stage_repo)
        self._open(look)

    def say(self, repo: dict) -> None:
        """The customer's line about what is still drawn with code, on the behaviour row the "ready" message reads. Called when nothing changes the version any more."""
        if self.shipped and X.CR._sha(repo) != self.shipped:          # the picture reviewer replaced the version that was measured: what is said is about the one that ships
            look = self._look(X.CR._sha(repo), 'shipped', repo)
            now = [f['kind'] for f in look['findings']]
            two = self.record['looks'][0]['measure'], self.record['looks'][-1]['measure']
            still = left_over(*two) | ({'world'} if thinner(*two) else set()) if look['status'] == 'REVIEWED' else set()
            self.kinds = now + [k for k in self.kinds if k in still and k not in now]
            self.record.pop('open_findings', None)
            self.record['shipped_look'] = 'measured' if look['status'] == 'REVIEWED' else f"the version that ships was not measured, nothing is said about it: {look['reason']}"
        row, state = self.stage.last_behavior, self.stage.state
        lines = game_lines.drawn_lines(self.kinds, state.lang)
        if row and lines:
            self.stage.last_behavior = dict(row, customer_lines=[*(row.get('customer_lines') or []), *(x for x in lines if x not in (row.get('customer_lines') or []))])


def install(engine, *, gateway, stage) -> None:
    getattr(engine, 'core', engine).game_drawn_return = DrawnReturn(gateway, stage)


def _stage(engine) -> DrawnReturn | None:
    stage = getattr(getattr(engine, 'core', engine), 'game_drawn_return', None)
    return stage if isinstance(stage, DrawnReturn) else None


def run(engine, result, *, resumed_stage: str | None = None, recovered: bool = False):
    stage = _stage(engine)
    return stage.run(getattr(engine, 'core', engine), result, resumed_stage=resumed_stage, recovered=recovered) if stage else result


def say(engine, result) -> None:
    stage = _stage(engine)
    if stage:
        try:
            stage.say(result.repository)
        except Exception as exc:        # noqa: BLE001 -- the game passed and is delivered; a control exception goes up from _failed
            stage.kinds = []
            stage._failed(exc)


def evidence(engine) -> dict:
    stage = _stage(engine)
    return {'game_drawn_return': {**stage.record, 'still_drawn': list(stage.kinds)}} if stage else {}
