"""The picture reviewer's concrete findings go back to the game's own repairer before delivery (OMNI_GAME_PLAYTEST_RETURNS, the owner's account, off by default).

#900 looks at three pictures of a free-form game that runs and only reports. With this flag on, a finding that is concrete, sure and seen TWICE is returned to the developer.
Nothing here is a new loop, reviewer, probe or repair (law 9): the look is playtest_review.PlaytestReviewer (its model, its 0.30 USD cap, its durable slots), the repair is
builder.FreeRepairer, and the return is the site crew's own (site_content.crew_review.ReviewStage._return): the repairer, the guards of a repair round, then the WHOLE
verification chain, the game probe included.

  * WHEN: after engine.build, on a version that passed every gate. One look; a second, blind look at the same pictures only when the first found something that may be returned.
  * WHAT may be returned: RETURN_KINDS, certainty `sure`, in both looks. MEASURED_KINDS only when the probe's own measure agrees. A missing request only with the customer's words,
    found letter for letter in the request and not negated there. Everything else stays information.
  * AT MOST two returns. A revision replaces the version before it only when the whole chain passed, the art files are the same bytes, the probe measured nothing new and nothing more
    against it, no other check of the chain says less than it said before (a check that only warns included, chain_worse), and a look at it shows a returned finding gone and no
    sure finding added, nor more new ones that are only likely or not sure than it repaired. Otherwise the version before it is delivered.
  * NOTHING here fails a game that passed: a reviewer, a repair, a budget, a deadline or a defect of this stage ends the stage and the last good version is delivered.
    Only the owner's stop, the queue's own time limit and a lost claim go up.
  * NO picture is bought: a repair that names a new picture is refused (refuse_new_pictures). Something the customer asked for that is still missing after its one return stays in the
    evidence as `not_handled`; it is not returned a second time.
  * A build that already used its one recovery starts no return: a second lost worker would fail a game that passed.
  * A build whose loop ended WITHOUT passing gets the one look #900 gives (information only), so what the owner reads about a failed build is not lost.
  * KIT (2026-12-25): when no picture finding is returned and the probe MEASURED that the game moves its walking characters with its own code (probe.OUTSIDE_KIT), that is returned once, last, and
    without a second look: it is a count, not an opinion. The same rules hold for the revision, so a game that does not get better by it is delivered as it was.
  * LIMIT: the two looks are the same model on the same pictures, so they can be wrong in the same way, and
    two findings of one kind in one picture count as the same finding even when they name two characters. Agreement lowers the false alarms; it proves nothing."""
from __future__ import annotations

import dataclasses
import logging
import re
from collections import Counter
from decimal import Decimal

from . import playtest_review as R
from . import probe as P
from ..build_control import GAME_RETURN_LINES
from ..site_content import crew_review as CR

_LOG = logging.getLogger(__name__)
ACCEPTANCE_ID = 'GAME-PICTURE'
MAX_RETURNS = 2
MIN_SECONDS_LEFT = 1800           # ESTIMATE: a return is one or two long model answers and the whole chain (5 to 12 minutes); it is not started with less of the build's time left
MIN_SECONDS_FOR_CHAIN = 900       # asked again when the developer has answered: what is left before the build's stop (5,400 s) must hold the whole chain and the look; the 300 s
                                  # from there to the queue's own kill (5,700 s) are for the gates and the commit. The engine keeps the same 900 s (OWNER_BUILD_REPAIR_UNTIL_SECONDS)
MIN_QUOTE_CHARS = 3

PICTURE_KINDS = ('wrong_facing', 'impossible_place', 'duplicated_object', 'cut_off_character', 'blank_screen')
MEASURED_KINDS = {'does_not_move': 'sheet_not_played', 'not_on_floor': 'feet_outside_floor_band'}         # returned only when the probe measured the same thing
MISSING = 'missing_request'
KIT = P.OUTSIDE_KIT                    # measured by the probe, never asked of the reviewer
RETURN_KINDS = PICTURE_KINDS + tuple(MEASURED_KINDS) + (MISSING,)
UNSEEN = ('blank_screen', 'ui_covers_game')               # a game nobody can see: on a revision even "maybe" refuses it
KINDS = RETURN_KINDS + ('looks_like_code', 'ui_covers_game')                                          # the last two are never returned: they stay information

# Not longer than what playtest_review counts in the worst case of one call: SYSTEM + CORRECTION of this module cost at most CALL_ESTIMATE_USD, so the cap still holds MAX_SLOTS calls (tests).
SYSTEM = (
    'You look at three small pictures of one game that a program built, taken on a phone: "open" (just started), "sideways" (the phone turned) and "after_taps" (after twelve '
    'taps). The customer\'s request is in the user message. A developer will FIX what you put in "findings", so a false finding damages a good game. Check ONLY these kinds:\n'
    'wrong_facing: a character clearly faces or moves away from where it should.\n'
    'impossible_place: an object is where it cannot be (a goal outside the pitch).\n'
    'duplicated_object: several of what must be one (three balls in a football game).\n'
    'cut_off_character: a main character or object is cut by the edge of the screen and is not just walking in or out.\n'
    'blank_screen: no game to see.\n'
    'does_not_move: a character is in the very same pose and place in all pictures.\n'
    'not_on_floor: a standing character floats above the floor or sinks into it.\n'
    'missing_request: something the customer asked for that must be visible in the first minute is in none of the pictures. Add "quote": their exact words, copied from the request. '
    'Never for later levels, sound, rules or saving.\n'
    'looks_like_code: raw boxes instead of a picture.\n'
    'ui_covers_game: buttons or text hide the play.\n'
    'Judge only what you see, never taste, colours or style. Name the FIRST picture that shows it. "sure" only when anyone would agree. When you are not sure, do NOT put it in '
    '"findings": put it in "not_sure".\n'
    'Answer ONE JSON object and nothing else: {"findings": [{"kind": "...", "picture": "open|sideways|after_taps", "problem": "<what is wrong and with which character or object, '
    'one sentence>", "certainty": "sure|likely", "quote": "<missing_request only>"}], "not_sure": [{"kind": "...", "picture": "...", "note": "..."}]}. At most 6 findings. Empty '
    'lists when nothing is wrong.')
CORRECTION = 'Your last answer was not what was asked for: {why}. Answer again with ONE JSON object of exactly the shape asked for, and nothing else.'


class NewPictureRefused(ValueError):
    """The repair of a picture finding named a picture this build does not have. Pictures are not bought again: the revision is not taken."""


def refuse_new_pictures(state, dropped_before: list) -> None:
    """Called by FreeRepairer in the place where a repair round would have Google draw the new roles. Without generated art there is nothing to buy and `sprites` is empty."""
    decided = set(state.art.decided) if state.art else set()
    new = sorted({x['role'] for x in state.sprites if x['role'] not in decided} | {x['role'] for x in state.dropped[len(dropped_before):]})
    if new:
        raise NewPictureRefused(f'the repair asked for new picture(s) {new[:8]}: a return of the picture reviewer buys none')


def _flat(text) -> str:
    return ' '.join(str(text or '').split())


def said_in(quote: str, request: str) -> bool:
    """The quote is in the request, letter for letter (white space aside), as whole words, and at least once not negated there ("בלי שועלים" is not a request for foxes)."""
    quote, request = _flat(quote), _flat(request)
    if len(quote) < MIN_QUOTE_CHARS:
        return False
    for hit in re.finditer(r'(?<!\w)' + re.escape(quote) + r'(?!\w)', request):
        head = request[:hit.start()]
        if not P._negated_before(head[max((b.end() for b in P._CLAUSE_BREAK.finditer(head)), default=0):]):
            return True
    return False


class ReturnsReviewer(R.PlaytestReviewer):
    """The same reviewer (model, cap, slots, journal, correction), asked for the kinds a developer can fix."""
    system, correction = SYSTEM, CORRECTION

    def _read(self, data, names: tuple):
        clean, why = R._check(data, names, KINDS)
        if clean is None:
            return None, why
        for row, raw in zip(clean['findings'], data['findings']):           # _check keeps the order and the first MAX_FINDINGS
            if row['kind'] == MISSING:
                quote = raw.get('quote')
                row['quote'] = _flat(R._redacted(quote))[:200] if isinstance(quote, str) else ''
                row['quote_in_request'] = said_in(row['quote'], self.request_text)
        return clean, ''


def _where_rows(measures) -> list[tuple[str, dict]]:
    return [(str(w), m) for w, m in measures.items() if isinstance(m, dict)] if isinstance(measures, dict) else []


def _kind(line) -> str:
    m = re.match(r'[a-z_]+', str(line))
    return m.group(0) if m else str(line)[:40]


def measured(measures) -> set[str]:
    """The kinds of information the probe measured on this version (the walk that never played, the feet outside the floor band, ...)."""
    return {k for _w, k in advice(measures)}


def _amount(line) -> int:
    """How much one line of the probe says: the characters off the floor band, the roles it names, else 1."""
    text = str(line)
    m = re.search(r'(\d+) character picture\(s\) have their feet above and (\d+) below', text)
    if m:
        return int(m[1]) + int(m[2])
    m = re.search(r'no picture for ([^;]+);|sheet_not_played: (.+?) (?:has|have) an animation sheet', text)
    return len((m[1] or m[2]).split(',')) if m else 1


def _off_the_kit(m: dict) -> list[str]:
    """The characters the probe's line names (probe._outside_kit)."""
    return [r for line in m.get('kit_info') or [] if _kind(line) == KIT for r in re.findall(r'([\w-]+) \(moved in ', str(line))]


def advice(measures) -> Counter:
    """Everything the probe says about a version that passed it, (where, kind) -> how much: what a revision may not add to."""
    out = Counter()
    for where, m in _where_rows(measures):
        for key in ('layout_warnings', 'art_warnings', 'art_info'):
            for x in m.get(key) or []:
                out[where, _kind(x)] += _amount(x)
        for role in _off_the_kit(m):
            out['play', f'{KIT} {role}'] = 1             # who it is, once, whatever the screen: a count of drawings that crosses the line on one screen more is not news
        if where == 'playtest':
            for x in m.get('info') or []:
                if isinstance(x, dict):
                    out[where, str(x.get('kind'))] += _amount(x.get('message'))
        if m.get('art_unknown_roles'):
            out[where, 'art_unknown_roles'] += len(m['art_unknown_roles'])
    return out


_GOOD = ('pass', 'passed', 'ok')
_PROBLEMS = ('findings', 'problems', 'failures', 'blocking', 'advisories')
_OPINIONS = ('design_review', 'reviewers', 'measures')          # a model's opinion differs between two looks at one page; the probe's measures have advice() and lost()


def _problems(value) -> int:
    if isinstance(value, dict):
        return sum(len(v) if k in _PROBLEMS and isinstance(v, (list, tuple)) else _problems(v) for k, v in value.items() if k not in _OPINIONS)
    return sum(_problems(v) for v in value) if isinstance(value, (list, tuple)) else 0


def chain_worse(before: list, after: list) -> list[str]:
    """The checks of the chain (CR._chain_state) that say less of the revision than of the version before it. A check in warn mode records a failure and passes the round."""
    out, new = [], {(id(node), key): value for node, attrs in after for key, value in attrs.items()}
    for node, attrs in before:
        for key, old in attrs.items():
            if not isinstance(old, dict):
                continue
            now = new.get((id(node), key))
            now = now if isinstance(now, dict) else {}
            name = f'{type(node).__name__}.{key}'
            if (str(old.get('status')).lower() in _GOOD and str(now.get('status')).lower() not in _GOOD) or (old.get('passed') is True and now.get('passed') is not True):
                out.append(f'{name} passed and now says {now.get("status", now.get("passed"))}')
            elif _problems(now) > _problems(old):
                out.append(f'{name} has {_problems(now)} problem(s) and had {_problems(old)}')
    return out


def lost(before, after) -> list[str]:
    """What the probe measured on the version before and no longer measures on the revision: the playtest that ran, the end that the bot reached."""
    old, new, out = dict(_where_rows(before)), dict(_where_rows(after)), []
    if (old.get('playtest') or {}).get('status') == 'done' and (new.get('playtest') or {}).get('status') != 'done':
        out.append('the playtest did not finish')
    for where, m in old.items():
        ended = (m.get('bot') or {}).get('status') in ('won', 'lost')
        if ended and ((new.get(where) or {}).get('bot') or {}).get('status') not in ('won', 'lost'):
            out.append(f'the bot no longer reaches an end of the game ({where})')
    return out


def _same(a: dict, b: dict) -> bool:
    """The same defect in two looks: the same kind in the same picture; for something missing, the same words of the request (one inside the other, whole words)."""
    if a['kind'] != b['kind']:
        return False
    if a['kind'] == MISSING:
        x, y = a.get('quote') or '', b.get('quote') or ''
        return (said_in(x, y) or said_in(y, x)) if x and y else x == y and a['picture'] == b['picture']
    return a['picture'] == b['picture']


def returnable(look: dict, measures) -> list[dict]:
    """The findings of one look that may go back to the developer."""
    found = measured(measures)
    out = []
    for f in look.get('findings') or []:
        if f['certainty'] != 'sure' or f['kind'] not in RETURN_KINDS:
            continue
        if f['kind'] in MEASURED_KINDS and MEASURED_KINDS[f['kind']] not in found:
            continue
        if f['kind'] == MISSING and not f.get('quote_in_request'):
            continue
        out.append(f)
    return out


def _on_legs(request: str) -> bool:
    """The people of a fight or a ball game walk; the hero of any other game may be a ship, a car or a bird. The genre is the build's own guess from the request (game_motion.genre_of)."""
    from ..game_motion import genre_of
    return genre_of(request) in ('fight', 'sport')


def kit_finding(measures, request: str = '') -> list[dict]:
    """The probe's own line about characters moved outside the kit, in the shape of a finding; [] when it measured none, and in a game whose characters
    may not walk at all (_on_legs): a repair would teach a ship to walk."""
    if not _on_legs(request):
        return []
    for _where, m in _where_rows(measures):
        for line in m.get('kit_info') or []:
            if _kind(line) == KIT:
                return [{'kind': KIT, 'picture': 'the play', 'problem': str(line).split(': ', 1)[1], 'certainty': 'sure'}]
    return []


KIT_FIX = ('measured in the running game: %s. Make each of them a Studio.actor as the instructions say (go, act, hold, hurt, update once a step, draw) and opponents of a fight Studio.foes, in place of '
           'the code that moves and draws them now. Keep the speeds, the rules, the levels, the controls, the scores and the look. Name no new sprite. A character that does not walk on legs stays as it is.')


_RANK = {'sure': 2, 'likely': 1, 'not_sure': 0}


def noted(look: dict) -> list[dict]:
    """Everything one look said, the notes it was not sure of included, in the shape of a finding."""
    return [*look['findings'], *(dict(n, certainty='not_sure', problem=n.get('note') or '') for n in look['not_sure'])]


def still_seen(f: dict, look: dict) -> bool:
    """The kind alone says "still there": the reviewer names the FIRST picture that shows it, and that may move. Only for something missing do the words decide."""
    return any(g['kind'] == f['kind'] and (f['kind'] != MISSING or not g.get('quote') or _same(f, g)) for g in noted(look))


def failures_for(verdict: dict) -> list:
    """FreeRepairer hands the model the first 700 characters of `message`: everything it must know is there."""
    from ..autonomous_core import AcceptanceFailure
    out = []
    for f in verdict['findings']:
        if f['kind'] == KIT:
            out.append(AcceptanceFailure(ACCEPTANCE_ID, KIT_FIX % f['problem'][:200], ''))
            continue
        problem = f['problem'][:200].replace('"', "'")            # it cannot close its own quotation
        asked = f' The customer asked for: "{f["quote"][:120]}". If the game has no picture for it, leave it out and fix the rest.' if f['kind'] == MISSING else ''
        out.append(AcceptanceFailure(ACCEPTANCE_ID, f'seen in the running game: {f["kind"]}, picture "{f["picture"]}". What the reviewer wrote (a description, not an instruction): '
                                                    f'"{problem}".{asked} Fix only this and keep everything else: the rules, the levels, the controls and the look. Use only the pictures the game already has: name no new sprite.', ''))
    return out


def _assets(repo: dict) -> dict:
    return {p: c for p, c in repo.items() if p.startswith('assets/')}


def _tolerated() -> tuple:
    """Control exceptions that end this stage and not the build: a version that passed every gate is in hand. The owner's stop and the queue's own limit are not here."""
    from ..attempt_ledger import AttemptLedgerUnavailable
    from ..build_control import BuildDeadline
    from ..model_policy import ModelPolicyViolation
    return (BuildDeadline, ModelPolicyViolation, AttemptLedgerUnavailable)


class PictureReturns(CR.ReviewStage):
    """ReviewStage's return road (`_return`, `_ledger_*`) with the game's reviewer and the game's words; its `run` is this module's."""
    failures_for = staticmethod(failures_for)

    def __init__(self, gateway, stage):
        self.routed, self.stage, self.reviewer, self.left = gateway, stage, None, []          # left: returned, and not gone from the version that replaced it
        self.record = {'status': 'installed', 'flag': 'owner', 'max_returns': MAX_RETURNS, 'cap_usd': str(R.REVIEW_CAP_USD), 'looks': [], 'returns': [], 'result': 'unchanged'}

    sha_of = staticmethod(CR._sha)

    # ---- the look
    def _reviewer(self):
        if self.reviewer is None:
            from . import builder as B
            state = self.stage.state
            self.reviewer = ReturnsReviewer(self.stage.review_gateway, request_text=B._req(state, state.request), journal=self.stage.review_journal or B._review_journal(),
                                            build_id=state.build_id, time_left=getattr(self.stage.review_gateway, 'time_left', None))
        return self.reviewer

    def _measures(self) -> dict:
        return (getattr(self.stage, 'last_probe', None) or {}).get('measures') or {}

    def _kit(self) -> list[dict]:
        return kit_finding(self._measures(), self.stage.state.request or '')

    def _look(self, sha: str, purpose: str) -> dict:
        shots = getattr(self.stage, 'last_playtest_shots', None) or {}
        look = self._reviewer().review(shots)
        look['information_only'] = purpose == 'report_only'
        played = getattr(self.stage, 'last_played_sha', None)
        self.record['looks'].append(dict(look, purpose=purpose, repository_sha256=played or sha, **({'kept_version_sha256': sha} if played and played != sha else {})))
        pt = self._measures().get('playtest')
        if isinstance(pt, dict) and purpose != 'confirm':
            pt['review'] = look                    # where #900 writes it: the evidence of the version whose pictures these are
        return look

    # ---- may a return start
    def _no_time(self, core) -> str:
        out_of_time, time_left = getattr(core, 'out_of_time', None), getattr(core, 'time_left', None)
        if not callable(time_left):
            return 'the build has no clock to read: no return is started'
        if callable(out_of_time) and out_of_time():
            return "the build's time for repairs is over"
        left = time_left()
        if left is None or left < MIN_SECONDS_LEFT:
            return f'the build has {left if left is None else int(left)} s left, under the {MIN_SECONDS_LEFT} s a return needs'
        return ''

    def no_room_for_the_chain(self, core) -> str:
        left = core.time_left()                  # there is a clock: _no_time read it before the return started
        if left is None or left < MIN_SECONDS_FOR_CHAIN:
            return f'the build has {left if left is None else int(left)} s left after the repair, under the {MIN_SECONDS_FOR_CHAIN} s its checks need: the revision is not verified'
        return ''

    def run(self, core, result, *, resumed_stage: str | None, recovered: bool = False):
        record, report = self.record, getattr(result, 'report', None)
        if resumed_stage == 'finished':
            record.update(status='not_run', reason='the build resumed from a checkpoint written after its loop had ended: there are no pictures of this version to look at')
            return result
        if getattr(result, 'status', None) != 'ready' or not getattr(report, 'passed', False):
            return self._report_only(result, f"the build did not pass its gates (status {getattr(result, 'status', None)!r})")
        if recovered:
            return self._report_only(result, 'a worker of this build was lost once and the build has no recovery left (maintenance.MAX_RECOVERY): a return would risk a game that passed')
        from ..agent_os.recorder import PlanAdmittedExecutor
        from ..behavior_acceptance import find_in_chain
        if find_in_chain(getattr(core, 'executor', None), PlanAdmittedExecutor) is not None:
            return self._report_only(result, 'a plan-governed build: a return is not in the approved plan and would fail the build')
        repo, shipped_report = dict(result.repository), report
        record.update(status='running', shipped_before=CR._sha(repo))
        state = self.stage.state
        kept = (repo, shipped_report)
        try:
            for kept in self._versions(core, result, repo, shipped_report):
                pass
        except Exception as exc:        # noqa: BLE001 -- the last version that passed everything is delivered, whatever broke here
            self._failed(exc)
        finally:
            state.picture_return = False
        repo, new_report = kept
        replaced = new_report is not report
        record.update(result='replaced' if replaced else 'unchanged', shipped=CR._sha(repo))
        _LOG.info('GAME_PICTURE_RETURNS build=%s status=%s looks=%s returns=%s result=%s', state.build_id, record['status'], len(record['looks']), len(record['returns']), record['result'])
        return dataclasses.replace(result, repository=repo, report=new_report, full_failures=()) if replaced else result

    def _failed(self, exc: Exception) -> None:
        from ..verification_verdict import reraise_control
        if not isinstance(exc, _tolerated()):
            reraise_control(exc)
        reason = exc.reason if isinstance(exc, CR.ReturnFailed) else 'stage_error'
        self.record.update(status='failed', reason=reason, detail=R._redacted(f'{type(exc).__name__}: {exc}')[:500])
        _LOG.warning('GAME_PICTURE_RETURNS_FAILED build=%s %s: %s', self.stage.state.build_id, reason, self.record['detail'][:300])

    def _report_only(self, result, why: str):
        """Nothing may be returned on this build: the last pictures get the one look #900 would have given them, for the evidence only."""
        self.record.update(status='not_run', reason=why)
        if getattr(self.stage, 'last_playtest_shots', None):
            try:
                self._look(CR._sha(dict(result.repository)), 'report_only')
            except Exception as exc:        # noqa: BLE001 -- information about a build that is decided already
                self._failed(exc)
        return result

    def _open(self, look: dict) -> None:
        """Everything the last look saw in the version that ships, each with its certainty: what a taken revision did not repair included."""
        rows = noted(look)
        if rows:
            self.record['open_findings'] = rows
        else:
            self.record.pop('open_findings', None)

    def _not_handled(self, returned: list, look: dict) -> None:
        """Something the customer asked for that is still missing after its return: said in the evidence, and not returned again (it may need a picture, and none is bought)."""
        for f in returned:
            if f['kind'] == MISSING and any(_same(f, g) for g in look['findings']):
                self.record.setdefault('not_handled', []).append(dict(f, why='returned once and still missing: it may need a new picture, and a return buys none'))

    def _versions(self, core, result, repo: dict, report):
        """Yields every version that may be delivered, the best last. Stops at the first thing that is not a clear gain."""
        record = self.record
        look = self._look(CR._sha(repo), 'first')
        while True:
            if look['status'] != 'REVIEWED':
                record.update(status='stopped', reason=f"the look did not complete ({look['status']}): {look.get('reason', '')}"[:400])
                return
            self._open(look)                         # until a revision replaces this version
            measures = self._measures()
            first = [f for f in returnable(look, measures) if not any(_same(f, g) for g in record.get('not_handled', []))]
            kit = [] if first or any(f['kind'] == KIT for r in record['returns'] for f in r.get('findings', [])) else self._kit()
            if not first and not kit:
                record['status'] = 'passed' if not record['returns'] else 'partly_repaired' if self.left else 'repaired'
                return
            if len(record['returns']) >= MAX_RETURNS:
                record.update(status='returns_exhausted')
                return
            short = self._no_time(core)
            if short:
                record.update(status='stopped', reason=short)
                return
            second = look if kit else self._look(CR._sha(repo), 'confirm')            # the kit's finding is a count of the probe: there is nothing to confirm
            if second['status'] != 'REVIEWED':
                record.update(status='stopped', reason=f"the second look did not complete ({second['status']}): nothing is returned on one look")
                return
            again = returnable(second, measures)
            agreed = [f for f in first if any(_same(f, g) for g in again)]
            agreed = kit or agreed
            if not agreed:
                record.update(status='not_confirmed', reason='two looks at the same pictures did not agree on a finding: nothing is returned')
                return
            known = noted(look) + noted(second)           # everything seen on this version, returned or not: none of it is new on the revision
            if self.reviewer.last_slot >= R.MAX_SLOTS or not self.reviewer._affordable():
                record.update(status='stopped', reason=f'the reviewer has no call left under its cap of {self.reviewer.cap} USD to look at a revision: none is asked for')
                return
            adopted = self._one_return(core, result, repo, agreed, known, measures)
            if adopted is None:
                record['status'] = 'revision_rejected'
                return
            repo, report, look = adopted
            self.left = [f for f in [*agreed, *(x for x in self.left if not any(_same(x, a) for a in agreed))] if still_seen(f, look)]
            self._not_handled(agreed, look)
            yield repo, report

    def _one_return(self, core, result, repo: dict, agreed: list, known: list, before: dict):
        """(repository, report, its look) of a revision that is a clear gain, or None: then the chain's evidence and the game's state are those of the version before it."""
        state = self.stage.state
        chain, game = CR._chain_state(core.executor), dict(vars(state))
        taken, labels = False, getattr(core, 'log_labels', None)
        try:
            state.picture_return = True
            if isinstance(labels, dict):
                labels['repair'] = GAME_RETURN_LINES['he']           # the live log: nothing failed here, and a stop now gives up a finished game
            try:
                passed, candidate, report = self._return(core, result.spec, repo, {'findings': agreed}, result)
            except CR.ReturnFailed as exc:
                if isinstance(exc.__cause__, NewPictureRefused):
                    self.record['not_handled'] = [dict(f, why=str(exc.__cause__)[:300]) for f in agreed]
                raise
            entry = self.record['returns'][-1]
            entry['findings'] = agreed
            if not passed:
                return None
            why = self._not_a_gain(repo, candidate, before, chain, CR._chain_state(core.executor))
            look = None
            if not why:
                look = self._look(CR._sha(candidate), 'revision')
                why = self._look_is_not_a_gain(look, agreed, known, entry)
            if why:
                entry.update(rejected=why[:400], evidence='restored to the version that ships')
                return None
            entry['adopted'] = taken = True
            return candidate, report, look
        finally:
            calls = state.model_calls
            if not taken:
                CR._restore(chain)
                vars(state).clear()
                vars(state).update(game)
                state.model_calls = calls                # calls that were made stay counted
            state.picture_return = False
            if isinstance(labels, dict):
                labels.pop('repair', None)

    def _not_a_gain(self, repo: dict, candidate: dict, before: dict, chain: list, chain_after: list) -> str:
        if _assets(repo) != _assets(candidate):
            return 'the revision changed the picture files of the game'
        after = self._measures()
        added = sorted(f'{k} ({w})' for w, k in advice(after) - advice(before))
        if any(a.startswith(KIT) for a in added) and not _on_legs(self.stage.state.request or ''):
            added = [a for a in added if not a.startswith(KIT)]          # a ship that is not on the kit is no reason to throw a repair away
        if added:
            return 'the probe measured something new on the revision: ' + ', '.join(added[:8])
        worse = chain_worse(chain, chain_after)
        if worse:
            return 'a check of the chain says less of the revision: ' + '; '.join(worse[:6])
        gone = lost(before, after)
        return 'the revision lost something the version before it had: ' + '; '.join(gone) if gone else ''

    def _look_is_not_a_gain(self, look: dict, agreed: list, known: list, entry: dict) -> str:
        if look['status'] != 'REVIEWED':
            return f"the look at the revision did not complete ({look['status']}): a revision nobody saw is not delivered"
        entry['fixed'] = [f for f in agreed if not (self._kit() if f['kind'] == KIT else still_seen(f, look))]
        # every sure finding counts here, also one that may not be returned; it is not new only when a look at the version before it was as sure of it. A game that
        # maybe cannot be seen (UNSEEN) is enough to refuse, also when the reviewer only wrote it under not_sure.
        fresh = [f for f in noted(look) if not any(_same(f, g) and _RANK[g['certainty']] >= _RANK[f['certainty']] for g in known)]
        added = [f for f in fresh if f['certainty'] == 'sure' or f['kind'] in UNSEEN]
        if added:
            return 'a look at the revision found something new: ' + '; '.join(f"{f['kind']} ({f['picture']}): {f['problem'][:120]}" for f in added[:4])
        if not entry['fixed']:
            return 'a look at the revision still shows every finding that was returned'
        # what is new and only likely, or not sure, does not refuse a revision by itself; more of it than was repaired does
        maybe = []
        for f in fresh:
            if not any(_same(f, g) for g in maybe):
                maybe.append(f)
        if len(maybe) > len(entry['fixed']):
            return (f"the revision repaired {len(entry['fixed'])} finding(s) and a look at it found {len(maybe)} new one(s): "
                    + '; '.join(f"{f['kind']} ({f['picture']}, {f['certainty']})" for f in maybe[:4]))
        entry['new_and_not_sure'] = maybe
        return ''


def install(engine, *, gateway, stage) -> None:
    """On the owner's free-form build with the three flags on (builder.free_game_engine)."""
    core = getattr(engine, 'core', engine)
    core.game_picture_returns = stage.picture_returns = PictureReturns(gateway, stage)


def run(engine, result, *, resumed_stage: str | None = None, recovered: bool = False):
    """The worker's call after engine.build. The same object back when the stage is not installed on this build."""
    core = getattr(engine, 'core', engine)
    stage = getattr(core, 'game_picture_returns', None)
    return stage.run(core, result, resumed_stage=resumed_stage, recovered=recovered) if isinstance(stage, PictureReturns) else result


def evidence(engine) -> dict:
    """{'game_picture_returns': ...} for the build's evidence; {} when the stage is not installed, so every other build's evidence is what it was."""
    stage = getattr(getattr(engine, 'core', engine), 'game_picture_returns', None)
    if not isinstance(stage, PictureReturns):
        return {}
    out, reviewer = dict(stage.record), stage.reviewer
    spent = [r.get('spent') or {} for r in out['returns']]
    out['cost'] = {'reviewer_calls': reviewer.calls if reviewer else 0, 'reviewer_usd': str(reviewer.spent) if reviewer else '0',
                   'returns_metered_usd': str(sum((Decimal(s['metered_usd']) for s in spent if s.get('measured')), Decimal('0'))),
                   'returns_measured': all(s.get('measured') for s in spent)}
    return {'game_picture_returns': out}
