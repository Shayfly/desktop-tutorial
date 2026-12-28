"""The brief judge on a free-form game (brief_judge.py; OMNI_BRIEF_JUDGE=owner, the owner's account): report only, at the END of the build, on the version that ships.

  * a run without a model (play_judge.py): response time, the pause button, a strip of pictures for each action button;
  * one call: the whole request (up to REQUEST_CHARS) and the playtest's three pictures -> what was asked and is seen, style_not_as_asked (a quote required) and
    unreadable_text;
  * one call: each button's strip and its label -> does it do what it says (one look);
  * one call, only when something was "no": a second, blind look at those words.
The model, the 0.30 USD cap of the build, the durable call slots and the journal are playtest_review's: these calls are longer than its own, so each one takes as many
slots as its worst case needs, and the cap holds by the same count across restarts. Nothing here is a finding, a failure or a repair."""
from __future__ import annotations

import json
import logging
import math
import time
from decimal import Decimal

from . import playtest_review as R
from . import probe as P
from . import play_judge as PJ
from .. import brief_judge as BJ

_LOG = logging.getLogger(__name__)
REQUEST_CHARS = 6000              # the request in the look's prompt, after the redaction
LOOK_MAX_TOKENS = 2500
BUTTON_MAX_TOKENS = 600
MIN_BUILD_SECONDS_LEFT = 600      # the judge is not started with less: the sandbox run (its client waits up to 240 s, RemoteSandboxConfig.timeout_seconds), requests of
                                  # 60 s each, and the build's own gates after it
JUDGE_SECONDS = 330               # no new request is started after this long in the judge
MAX_STYLE, MAX_UNREADABLE = 4, 3

LOOK_SYSTEM = (
    'You look at pictures of a game a program built. customer_request is what the customer asked for, in their words. You report only; nothing is changed by your answer.\n'
    'Answer ONE JSON object and nothing else: {"asked": [{"quote": "<their exact words, copied letter for letter from customer_request>", "seen": "yes"|"no"|"cannot_tell", '
    '"picture": "<open|sideways|after_taps or \\"\\">"}], "style_not_as_asked": [{"quote": "<their exact words about the look or style>", "picture": "..."}], '
    '"unreadable_text": [{"picture": "..."}]}.\n'
    '"asked": one entry for each concrete thing they asked for that a player could SEE. Never an entry for something they asked NOT to have. "cannot_tell" whenever you '
    f'are not sure. At most {BJ.MAX_ITEMS} entries.\n'
    '"style_not_as_asked": only when they asked for a look or a style in words and the pictures clearly do not have it. Never your own taste.\n'
    '"unreadable_text": only a picture with words or numbers that a player on a phone cannot read.' + BJ.GAME_RULES + BJ.CONTENT_RULE)
BUTTON_SYSTEM = (
    'Each picture is a strip of three moments of a game: before an on-screen button was pressed, just after, and a little later. The pictures are in the order of "buttons" '
    'in the user message, which gives each button\'s label and name. Say for each whether what happens looks like what the label says (a "kick" button: the character kicks). '
    'Answer ONE JSON object and nothing else: {"buttons": [{"button": "<the button id given>", "does_label": "yes"|"no"|"cannot_tell"}]}. "no" only when anyone would '
    'agree; "cannot_tell" when the pictures cannot show it, when the label is only a symbol you cannot read, or you are not sure.' + BJ.CONTENT_RULE)


class GameJudge(R.PlaytestReviewer):
    """playtest_review's reviewer (model, cap, journal, timeout) asked for the judge's calls."""

    def call(self, system: str, user: str, images: tuple, max_tokens: int) -> tuple[object, str, str, str]:
        """(answer, reason, detail, model). reason '' = answered."""
        worst = self.worst_of(system, user, images, max_tokens)
        if self.spent + worst > self.cap:
            return None, 'budget', f'{self.spent} USD spent and this call is assumed to cost up to {worst} USD', ''
        for _ in range(max(1, math.ceil(worst / R.CALL_ESTIMATE_USD))):
            blocked = self._reserve()
            if blocked:
                return None, 'budget', blocked, ''
        kwargs = dict(system=system, user=user, max_tokens=max_tokens, images=images)
        call_id = ''
        self.spent += worst          # held before anything is sent; _count puts the real cost in its place
        try:
            if getattr(self.gateway, 'accepts_task_tag', False):
                kwargs['task'] = R.TASK
            if getattr(self.gateway, 'accepts_call_id', False):
                from ..attempt_ledger import new_call_id
                call_id = kwargs['call_id'] = new_call_id()
                kwargs['exact_cap'] = True
            data = self._ask(kwargs)
        except Exception as exc:        # noqa: BLE001 -- a look that could not run is "not checked"
            from ..model_policy import ModelPolicyViolation
            R.reraise_control_but_budget(exc)
            self._count(None, call_id, worst)
            return None, 'budget' if isinstance(exc, ModelPolicyViolation) else 'outage', f'{type(exc).__name__}: {exc}', ''
        usage = getattr(self.gateway, 'last_usage', None)
        self._count(usage, call_id, worst)
        return data, '', '', getattr(usage, 'model', None) or ''

    def _count(self, usage, call_id: str, worst: Decimal) -> None:
        priced = R._ledger_cost(self.gateway, call_id)
        cost, basis = priced if priced is not None else R._spent(usage, self._day())
        if basis.startswith('estimate'):
            cost = worst
        self.spent += cost - worst
        self.calls += 1

    @staticmethod
    def worst_of(system: str, user: str, images: tuple, max_tokens: int) -> Decimal:
        """The same count as playtest_review.worst_call_usd, for this call's own length: the price of 2027, one token a character, the gateway's bound for a picture."""
        try:
            from ..intelligence.prices import price_at
            row = price_at(R.GAME_MODEL, R.WORST_PRICE_DATE)
            tokens = len(system) + len(user) + len(images) * R.PICTURE_TOKENS
            return ((Decimal(tokens) * row.input_per_million + Decimal(max_tokens) * row.output_per_million) / Decimal(1_000_000)).quantize(Decimal('0.001'), rounding='ROUND_UP')
        except Exception:       # noqa: BLE001 -- an unreadable price counts as dear, never as free
            return R.FALLBACK_ESTIMATE_USD * 2


def files_sha(repository: dict, paths) -> str:
    """The version hash of what is judged: the game's code, its page and its picture files."""
    return BJ.sha(json.dumps([[p, BJ.sha(str(repository.get(p) or '').encode('utf-8', 'surrogatepass'))] for p in sorted(paths)]).encode())


def _prior(core, executor):
    stage = getattr(core, 'game_picture_returns', None)
    return getattr(stage, 'reviewer', None) or executor._reviewer


def _play(executor, stored: dict) -> tuple[dict | None, str]:
    """The run without a model: in the build's sandbox, or in this machine's browser. (result, why not)."""
    files = stored['files']
    if executor.judge_runner is not None:
        return executor.judge_runner(stored), ''
    if executor._sandbox is not None:
        from ..browser_probe import BROWSER_PROFILE
        from ..sandbox_script import staged_script
        from .builder import PAGE_FILE
        staged, argv = staged_script({PAGE_FILE: stored['page'], **files}, 'free_game_judge', PJ.sandbox_script(P))
        out = executor._sandbox._run(staged, argv, 'free-game-judge', profile=BROWSER_PROFILE)
        got = PJ.parse(str(out.get('stdout', '')))
        return got, '' if got else 'the sandbox returned no result'
    import tempfile
    from pathlib import Path
    from ..repository_assets import decode
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / 'index.html').write_text(stored['page'], encoding='utf-8')
        for name, content in files.items():
            target = Path(d) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(decode(name, content))
        got = PJ.judge_dir(d, P)
    lines: list = []
    PJ.judge_emit(got, emit=lines.append)
    return PJ.parse('\n'.join(lines)), ''


def _measure(executor, stored: dict, record: dict) -> dict:
    """The run without a model, written into the record. Returns the strips."""
    try:
        got, why = _play(executor, stored)
    except Exception as exc:        # noqa: BLE001
        from ..verification_verdict import reraise_control
        reraise_control(exc)
        got, why = None, f'{type(exc).__name__}: {exc}'
    if not got or got.get('status') != 'done':
        for what in ('pause', 'timing', 'buttons'):
            BJ.not_checked(record, what, 'no_browser', why or str((got or {}).get('reason') or ''))
        return {}
    record['response'] = got.get('response') or []
    record['buttons'] = got.get('buttons') or []
    record['pause'] = got.get('pause')
    if got.get('response_not_measured') or got.get('presses_error'):
        for what in ('timing', 'buttons'):
            BJ.not_checked(record, what, 'no_browser', str(got.get('response_not_measured') or got.get('presses_error')))
    if not got.get('pause'):
        BJ.not_checked(record, 'pause', 'no_browser', str(got.get('pause_not_checked') or got.get('pause_error') or ''))
    return got.get('strips') or {}


def run_game(core, result, record: dict) -> str | None:
    """Fill the record for this game. Returns the game's language."""
    from ..behavior_acceptance import find_in_chain
    from . import builder as B
    executor = find_in_chain(getattr(core, 'executor', None), B.FreeProbeExecutor)
    if executor is None or not executor.judging:
        BJ.not_checked(record, 'asked', 'off', 'no judge on this engine (not the owner\'s own build, or a nightly one)')
        return None
    state = executor.state
    lang = state.lang
    stored = executor.last_judge
    repository = dict(getattr(result, 'repository', None) or {})
    report = getattr(result, 'report', None)
    if getattr(result, 'status', None) != 'ready' or not getattr(report, 'passed', False) or not stored or files_sha(repository, stored['paths']) != stored['sha256']:
        BJ.not_checked(record, 'asked', 'no_pictures', 'no play of the version that ships, or the build did not pass')
        return lang
    record['repository_sha256'] = stored['sha256']
    left = getattr(core, 'time_left', None)
    if callable(left) and left() is not None and left() < MIN_BUILD_SECONDS_LEFT:
        for what in ('asked', 'buttons', 'pause', 'timing'):
            BJ.not_checked(record, what, 'time')
        return lang
    began = time.monotonic()
    strips = _measure(executor, stored, record)
    shots = stored.get('shots') or {}
    names = tuple(n for n in P.PLAYTEST_SHOTS if shots.get(n) and len(shots[n]) <= R.MAX_PICTURE_BYTES)
    record['picture_sha256'] = {**{n: BJ.sha(shots[n]) for n in names}, **{f'button:{k}': BJ.sha(v) for k, v in strips.items()}}
    if executor.review_gateway is None:
        BJ.not_checked(record, 'asked', 'off', 'no gateway for a look on this build')
        return lang
    whole_request = R._redacted(B._req(state, state.request or ''))
    request = whole_request[:REQUEST_CHARS]
    prior = _prior(core, executor)
    judge = GameJudge(executor.review_gateway, journal=executor.review_journal or B._review_journal(), build_id=state.build_id)
    judge.spent = prior.spent if prior is not None else Decimal('0')
    looks_spent_before = judge.spent
    record.update(model=R.GAME_MODEL, cap_usd=str(R.REVIEW_CAP_USD), request_chars_sent=len(request))

    def ask(system, user, images, max_tokens):
        if time.monotonic() - began > JUDGE_SECONDS:
            return None, 'time', f'over {JUDGE_SECONDS} s in the judge', ''
        return judge.call(system, json.dumps(user, ensure_ascii=False), images, max_tokens)

    items, style = [], []
    if not names:
        BJ.not_checked(record, 'asked', 'no_pictures', 'the playtest gave no pictures')
    else:
        data, why, detail, model = ask(LOOK_SYSTEM, {'customer_request': request, 'pictures': list(names)}, tuple(shots[n] for n in names), LOOK_MAX_TOKENS)
        got = BJ.check_asked(data.get('asked') if isinstance(data, dict) else None, request, names)
        if why or got is None or not all(isinstance(data.get(k), list) for k in ('style_not_as_asked', 'unreadable_text')):
            for what in ('asked', 'style_what'):
                BJ.not_checked(record, what, why or 'invalid', detail)
        else:
            record['first_look'] = {'model': model}
            items, record['refused'] = got
            for row in data['style_not_as_asked'][:MAX_STYLE]:
                quote = row.get('quote') if isinstance(row, dict) else None
                if isinstance(quote, str) and BJ.said(quote, request):
                    style.append({'quote': R._redacted(' '.join(quote.split()))[:BJ.QUOTE_CHARS], 'picture': row['picture'] if row.get('picture') in names else '',
                                  'seen': 'no', 'looks': ['no'], **({'seen': 'cannot_tell', 'doubt': True} if BJ.negated(quote, request) else {})})
                else:
                    record['refused'].append({'why': 'a style finding with no quote of the request'})
            if len(whole_request) > len(request):
                BJ.not_checked(record, 'asked', 'partial')
            if len(data['style_not_as_asked']) > MAX_STYLE:
                BJ.not_checked(record, 'style_what', 'partial')
            record['unreadable_text'] = [{'picture': u['picture']} for u in data['unreadable_text'][:MAX_UNREADABLE] if isinstance(u, dict) and u.get('picture') in names]
            if not items:
                BJ.not_checked(record, 'asked', 'none')

    pressed = [b for b in record.get('buttons') or [] if b.get('changed') and b['button'] in strips]
    if pressed:
        data, why, detail, model = ask(BUTTON_SYSTEM, {'buttons': [{'button': b['button'], 'label': b['label'], 'name': b['aria']} for b in pressed]},
                                       tuple(strips[b['button']] for b in pressed), BUTTON_MAX_TOKENS)
        rows = data.get('buttons') if isinstance(data, dict) else None
        said = {r.get('button'): r.get('does_label') for r in rows if isinstance(r, dict)} if isinstance(rows, list) else {}
        if why or any(said.get(b['button']) not in BJ.SEEN for b in pressed):
            BJ.not_checked(record, 'buttons', why or 'invalid', detail)
        for b in pressed:
            b['does_label'] = said.get(b['button']) if said.get(b['button']) in BJ.SEEN else None
        record['buttons_look'] = {'model': model}
        doubted = [b for b in pressed if b['does_label'] == 'no']
        if doubted:          # "does not do what it says" is told only when a second, blind look says it too
            data, why, detail, model = ask(BUTTON_SYSTEM, {'buttons': [{'button': b['button'], 'label': b['label'], 'name': b['aria']} for b in doubted]},
                                           tuple(strips[b['button']] for b in doubted), BUTTON_MAX_TOKENS)
            rows = data.get('buttons') if isinstance(data, dict) else None
            again = {r.get('button'): r.get('does_label') for r in rows if isinstance(r, dict)} if isinstance(rows, list) else {}
            for b in doubted:
                if again.get(b['button']) != 'no':
                    b['does_label'] = 'cannot_tell'
                    BJ.not_checked(record, 'buttons', why or ('partial' if again.get(b['button']) in BJ.SEEN else 'invalid'), detail)
            record['buttons_second_look'] = {'model': model}

    no = [i for i in [*items, *style] if i['seen'] == 'no']
    if no:
        data, why, detail, model = ask(BJ.SECOND_SYSTEM + BJ.GAME_RULES + BJ.CONTENT_RULE, BJ.second_user(no, request, names),
                                       tuple(shots[n] for n in names), BJ.SECOND_MAX_TOKENS)
        got = BJ.check_asked(data.get('asked') if isinstance(data, dict) else None, request, names)
        second = None if why or got is None else got[0]
        record['second_look'] = {'model': model, 'answered': second is not None}
        if second is None:
            BJ.not_checked(record, 'asked', why or 'invalid', detail)
        BJ.confirm(no, second)
    record['asked'], record['style_not_as_asked'] = items, style
    record['calls'], record['spent_usd'] = judge.calls, str(judge.spent - looks_spent_before)
    _LOG.info('BRIEF_JUDGE_GAME build=%s calls=%s spent=%s', state.build_id, judge.calls, record['spent_usd'])
    return lang
