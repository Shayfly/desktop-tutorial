"""The action buttons of a free-form game (OMNI_GAME_BUTTONS, the owner's account; off by default).

The owner, 2026-12-28: he asked a game for 3 action buttons, got 2, and both only punched. The kit had two names and nothing told the code writer what he asked, and no check counted.

  * SYSTEM_BUTTONS: the kit's two more names, and the list the code writer returns beside its code: the in-game action buttons the customer asks for, each with a quote of the request.
    No new call: it is the call that writes the game. read() verifies it (quotes are in the request, at most 4, names unique); anything else is no reading, and nothing is returned for a count.
  * needed(): the motions those buttons need, so that their clips are bought first (game_motion._trial_order).
  * findings(): the play of the probe with a real finger on every action button (probe._real_controls, measures['button_actions']): what the player's character was ASKED to play, not pixels.
  * ButtonsReturn: a finding goes back to the game's repairer ONCE, after every check passed (the road of size_return.py). What remains is said to the customer. Nothing here fails a build.
Tests: tests/test_game_buttons.py, tests/test_game_buttons_browser.py. Mutations: tests/negative_controls/game_buttons.json, game_buttons_browser.json."""
from __future__ import annotations

import dataclasses
import re

from .. import game_lines as GL
from .. import game_motion as GM
from . import picture_returns as X

ACCEPTANCE_ID = 'GAME-BUTTONS'
MOST = 4
NAMES = ('action', 'action2', 'action3', 'action4')
MOTIONS = ('punch', 'kick', 'jump', 'block', 'special', 'crouch', 'dash', 'throw')

# ---- what the code writer is told and what it answers -----------------------------------------------------------------------------------------------------------
SYSTEM_BUTTONS = """
ACTION BUTTONS: a game may have UP TO FOUR. controls.buttons names them 'action', 'action2', 'action3', 'action4', each with a short label and an aria. The new ones are read as the first two are
(input.action3, input.action4, input.pressed('action3'), g.meter('action3', v)); on a computer they are the keys C and V. The kit lays them out under the right thumb.
EVERY BUTTON DOES ITS OWN THING WITH ITS OWN MOTION, never two buttons with one motion: a punch is s.p.act('punch'), a kick s.p.act('kick'), a jump s.p.jump(), a guard s.p.hold('block') in every step the
button is held, a heavy strike s.p.act('special'); anything else (a shot, a slash, a throw) is a move of the hero you name in "sprites" "moves" and play with s.p.act(its name).
WHAT THE CUSTOMER ASKS FOR: beside "code" return "action_buttons": a list of the action buttons IN THE GAME that the request itself asks for (not menu, pause or direction buttons, and not what an earlier
version had), each {"name": short and unique, "does": what it does, "motion": one of "punch", "kick", "jump", "block", "special", "crouch", "dash", "throw" or null, "quote": the words of the request
that ask for it, copied letter for letter}. [] when the request names none. When the request states how many it wants, also return "action_button_count": {"number": N, "quote": those words, letter for
letter}. When it says nothing about buttons, return neither. Declare in controls.buttons at least what you listed (at most 4; when more are asked, the 4 most important)."""


def _words(text) -> str:
    return ' '.join(str(text or '').split()).casefold()


_NUMBERS = {w: n for n, words in enumerate(('one אחד אחת واحد', 'two שני שתי שניים שתיים اثنان اثنين زرين زران', 'three שלושה שלוש שלושת ثلاثة ثلاث', 'four ארבעה ארבע ארבעת أربعة أربع',
                                              'five חמישה חמש خمسة خمس', 'six שישה שש ستة ست'), 1) for w in words.split()}


def numbers_of(text: str) -> list:
    return [int(w) if w.isdecimal() else _NUMBERS[w] for w in re.findall(r'\d+|[^\W\d_]+', _words(text)) if w.isdecimal() or w in _NUMBERS]


def _says(number: int, quote: str) -> bool:
    """The number the model gives is one its own quote holds, or the sum of those it holds; a quote with no number in it says nothing against it."""
    held = numbers_of(quote)
    return not held or number in held or number == sum(held)


def read(data, request: str) -> dict | None:
    """The buttons the model read in the request, verified by code: {'count': the buttons to build or None, 'asked': the customer's number (over 4 too) or None, 'words': what each does,
    'kinds': the motions known among them}, or None when the answer says nothing or anything in it does not hold: a quote that is not in the request, more than 4 in the list, a name twice."""
    if not isinstance(data, dict):
        return None
    listed, stated, said = data.get('action_buttons'), data.get('action_button_count'), _words(request)

    def quoted(row) -> bool:
        quote = row.get('quote') if isinstance(row, dict) else None
        return isinstance(quote, str) and bool(_words(quote)) and _words(quote) in said
    listed = [] if listed is None else listed
    if not isinstance(listed, list) or len(listed) > MOST or not all(quoted(r) and isinstance(r.get('name'), str) and r['name'].strip() for r in listed):
        return None
    if len({_words(r['name']) for r in listed}) != len(listed):
        return None
    number = None
    if stated is not None:
        number = stated.get('number') if quoted(stated) else None
        if type(number) is not int or not 1 <= number <= 20:
            return None
        if not _says(number, stated['quote']):          # its own quote says another number: the number is not used, the listed buttons are
            number = None
    count = max(len(listed), number or 0)
    if not count:
        return None
    return {'count': min(count, MOST), 'asked': count, 'words': [str(r.get('does') or r['name']).strip()[:60] for r in listed], 'kinds': [r['motion'] for r in listed if r.get('motion') in MOTIONS],
            'number': number, 'count_quote': ' '.join(stated['quote'].split())[:200] if number else None}


# ---- the motions they need ------------------------------------------------------------------------------------------------------------------------------------
_MOTION = {'punch': 'strike-a', 'kick': 'strike-b', 'jump': 'jump', 'block': 'block', 'special': 'special', 'crouch': 'crouch', 'dash': 'run'}
_SPORT_MOTION = {'kick': 'strike-a', 'throw': 'strike-b'}          # game_motion.SPORT_STRIKES


def needed(reading: dict | None, genre: str) -> list:
    """The motions the asked buttons need, in the order asked. An action Google's clips have no state for is a move of the role, which the code writer names."""
    out = []
    for kind in (reading or {}).get('kinds', []):
        motion = (_SPORT_MOTION if genre == 'sport' else {}).get(kind) or _MOTION.get(kind)
        if motion and motion not in out:
            out.append(motion)
    return out


# ---- what the play showed -------------------------------------------------------------------------------------------------------------------------------------
_SAME = {'strike-a': 'punch', 'action': 'punch', 'strike-b': 'kick'}
_STANDING = ('idle', 'walk', 'run', 'hit', 'fall', 'get-up', 'win', 'strike', 'hurt', 'down', 'up')


def _words_of(rows: list, idle: set) -> set:
    """What one press asked of the player: what the actor was told (by='actor'); only a game without an actor is judged by the states it posed."""
    real = [r for r in rows if r['w'] not in _STANDING and (r['by'], r['w']) not in idle]
    return {_SAME.get(r['w'], r['w']) for r in ([r for r in real if r['by'] == 'actor'] or real)}


def _shown(rows: list, idle: set) -> set:
    """What the player SEES for one press: the motion whose video the kit chose (physics.js find(), 'm'), else the word asked. Two words that play one clip are one motion."""
    real = [r for r in rows if r['w'] not in _STANDING and (r['by'], r['w']) not in idle]
    return {_SAME.get(r.get('m') or r['w'], r.get('m') or r['w']) for r in ([r for r in real if r['by'] == 'actor'] or real)}


def presses(measures: dict) -> dict | None:
    """probe._real_controls's measures['button_actions'] of the pass that made it: {'idle': [...], 'buttons': [{'button', 'asked': [...]}]}, or None when nothing was measured."""
    for m in (measures or {}).values():
        if isinstance(m, dict) and m.get('button_actions'):
            return m['button_actions']
    return None


def _read_by_the_code(name: str, code: str) -> bool:
    return bool(re.search(rf"""(?:pressed\s*\(\s*|\[\s*)['"]{name}['"]|\.{name}(?![\w'"])""", code))


def findings(measures: dict, code: str, reading: dict | None, *, ball: bool = False) -> list:
    """ONE WAY ONLY: a game is returned for FEWER buttons than the customer asked, never for more; for a button that does nothing; and for two buttons with one motion, except in a ball game
    (`ball`, or an actor of the code with sport: true), where a pass and a shot are the kick."""
    got = presses(measures)
    if got is None:
        return []
    buttons = got['buttons']
    idle = {(r['by'], r['w']) for r in got['idle']}
    out = []

    def say(kind: str, problem: str, **more) -> None:
        out.append({'kind': kind, 'picture': 'phone_sideways', 'certainty': 'sure', 'problem': problem, **more})
    count = (reading or {}).get('count')
    ball = ball or bool(re.search(r'\bsport\s*:\s*true', code or ''))
    if count and len(buttons) < count:
        say('button_count', f'the customer asked for {count} action buttons and the phone shows {len(buttons)}: declare {count} in controls.buttons ({", ".join(NAMES[:count])}), each with its own action', want=count, have=len(buttons))
    dead = [b['button'] for b in buttons if b['button'] and not _words_of(b['asked'], idle) and not _read_by_the_code(b['button'], code)]
    if dead:
        say('button_dead', f'the game never reads {", ".join(dead)}: a press does nothing. Read input.pressed(...) for every button and give it its own action')
    seen: dict = {}
    for b in buttons:
        words = frozenset(_shown(b['asked'], idle))
        if words:
            seen.setdefault(words, []).append(b['button'])
    for words, names in seen.items():
        if len(names) > 1 and not ball:
            say('buttons_same_motion', f'the buttons {" and ".join(names)} play the same motion ({", ".join(sorted(words))}): give each button its own action and motion')
    return out


# ---- what the customer reads ----------------------------------------------------------------------------------------------------------------------------------
LINES = {
    'he': {'button_count': 'כפתורי פעולה שביקשתם: {want}. במשחק: {have}.', 'button_dead': 'יש במשחק כפתור פעולה שלא עושה כלום.', 'buttons_same_motion': 'שני כפתורים במשחק מפעילים אצל הדמות את אותה תנועה.',
           'more': 'ביקשתם {want} כפתורי פעולה; במשחק יש מקום ל־4 לכל היותר.', 'no_clip': 'אין עדיין סרטון תנועה של {what}: בלחיצה הדמות נשארת בתמונת העמידה, ולא עושה תנועה אחרת במקומה.'},
    'en': {'button_count': 'Action buttons you asked for: {want}. In the game: {have}.', 'button_dead': 'The game has an action button that does nothing.', 'buttons_same_motion': 'Two buttons of the game give the character the same motion.',
           'more': 'You asked for {want} action buttons; a game has room for 4 at most.', 'no_clip': 'There is no motion video for {what} yet: on a press the character stays in its standing picture and no other motion is played instead.'},
    'ar': {'button_count': 'أزرار الحركة المطلوبة: {want}. في اللعبة: {have}.', 'button_dead': 'في اللعبة زر حركة لا يفعل شيئًا.', 'buttons_same_motion': 'زرّان في اللعبة يشغّلان الحركة نفسها للشخصية.',
           'more': 'طلبتم {want} أزرار حركة؛ في اللعبة مكان لأربعة على الأكثر.', 'no_clip': 'لا يوجد بعد فيديو لحركة {what}: عند الضغط تبقى الشخصية في صورة الوقوف، ولا تُشغَّل حركة أخرى بدلها.'},
}
_SAID = {'he': {'punch': 'אגרוף', 'kick': 'בעיטה', 'jump': 'קפיצה', 'block': 'הגנה', 'special': 'מכה מיוחדת', 'crouch': 'התכופפות', 'throw': 'זריקה', 'attack': 'מתקפה', None: 'אחת מפעולות הכפתורים'},
         'en': {'punch': 'a punch', 'kick': 'a kick', 'jump': 'a jump', 'block': 'a guard', 'special': 'the special strike', 'crouch': 'a crouch', 'throw': 'a throw', 'attack': 'an attack', None: 'one of the button actions'},
         'ar': {'punch': 'اللكمة', 'kick': 'الركلة', 'jump': 'القفزة', 'block': 'الدفاع', 'special': 'الضربة الخاصة', 'crouch': 'الانحناء', 'throw': 'الرمية', 'attack': 'الهجوم', None: 'إحدى حركات الأزرار'}}


def without_clip(measures: dict) -> list:
    """The motions a button asked for that the character has no video of (the actor's own answer): [word]."""
    got = presses(measures)
    return sorted({_SAME.get(r['w'], r['w']) for b in (got or {}).get('buttons', []) for r in b['asked'] if r['by'] == 'actor' and r.get('own') is False})


def told_buttons(got: dict, code: str, *, video: bool) -> list:
    """The buttons lines() says something about that a player also sees as "nothing changed": one the code never reads, and (`video`) one whose motion has no video."""
    idle = {(r['by'], r['w']) for r in got['idle']}
    return [b['button'] for b in got['buttons'] if b['button'] and (
        not _words_of(b['asked'], idle) and not _read_by_the_code(b['button'], code) or video and any(r['by'] == 'actor' and r.get('own') is False for r in b['asked']))]


def lines(measures: dict, code: str, reading: dict | None, *, lang: str, video: bool, ball: bool = False) -> list:
    """The customer's lines about the buttons of the version that ships; [] when all is as asked. `video`: the game's characters move by video (without it "no video" is said elsewhere)."""
    said = LINES.get(lang, LINES['he'])
    out = []
    if reading and reading.get('asked') and reading['asked'] > MOST:
        out.append(said['more'].format(want=reading['asked']))
    out += [said[f['kind']].format(want=f.get('want'), have=f.get('have')) for f in findings(measures, code, reading, ball=ball)]
    if video:
        names = _SAID.get(lang, _SAID['he'])          # a move of the role has an English name of the code writer's: never shown to the customer
        out += [said['no_clip'].format(what=names.get(w, names[None])) for w in without_clip(measures)]
    return list(dict.fromkeys(out))


def _no_clip_lines(lang: str, words: list) -> set:
    said, names = LINES.get(lang, LINES['he']), _SAID.get(lang, _SAID['he'])
    return {said['no_clip'].format(what=names.get(w, names[None])) for w in words}


# ---- one return to the repairer -------------------------------------------------------------------------------------------------------------------------------
def failures_for(verdict: dict) -> list:
    from ..autonomous_core import AcceptanceFailure
    return [AcceptanceFailure(ACCEPTANCE_ID, f"{f['problem']}. Fix only this and keep everything else: the rules, the levels, the look. Name no new sprite. A button that acts only near the ball or with a pickup is fine as it is.", '') for f in verdict['findings']]


class ButtonsReturn(X.PictureReturns):
    failures_for = staticmethod(failures_for)

    def __init__(self, gateway, stage):
        super().__init__(gateway, stage)
        self.record = {'status': 'installed', 'flag': 'owner', 'max_returns': 1, 'looks': [], 'returns': [], 'result': 'unchanged'}
        self.code = ''

    def _reading(self) -> dict | None:
        return getattr(self.stage.state, 'buttons_asked', None)

    def _ball(self) -> bool:
        return GM.genre_of(self.stage.state.request or '') == 'sport'

    def _found(self) -> list:
        return findings(self._measures(), self.code, self._reading(), ball=self._ball())

    def _look(self, sha: str, purpose: str) -> dict:
        return {'status': 'REVIEWED', 'findings': self._found(), 'not_sure': []}

    def _return(self, core, spec, repo, verdict, result):
        from .builder import CODE_FILE
        passed, candidate, report = super()._return(core, spec, repo, verdict, result)
        if passed:
            self.code = candidate[CODE_FILE]          # what the look after it is of
        return passed, candidate, report

    def _look_is_not_a_gain(self, look: dict, agreed: list, known: list, entry: dict) -> str:
        now, before = [f['kind'] for f in look['findings']], [f['kind'] for f in agreed]
        if presses(self._measures()) is None:
            return 'the buttons of the revision were not measured'
        if set(now) - set(before):
            return 'the revision has a new fault of its buttons: ' + ', '.join(sorted(set(now) - set(before)))
        entry['fixed'] = [k for k in before if k not in now]
        return '' if len(now) < len(before) else 'the buttons are as they were'

    def _report_only(self, result, why: str):
        self.record.update(status='not_run', reason=why)
        return result

    def run(self, core, result, *, resumed_stage: str | None, recovered: bool = False):
        from .builder import CODE_FILE
        self.code = (getattr(result, 'repository', None) or {}).get(CODE_FILE) or ''
        try:
            if getattr(result, 'status', None) == 'ready' and not self._found():
                self.record['status'] = 'nothing_to_return'
                return result
        except Exception as exc:        # noqa: BLE001 -- the game passed and is delivered; a control exception goes up from _failed
            self._failed(exc)
            return result
        out = super().run(core, result, resumed_stage=resumed_stage, recovered=recovered)
        if not self.record['returns']:
            return out
        self.code = out.repository.get(CODE_FILE) or ''
        return dataclasses.replace(out, repair_rounds=int(out.repair_rounds or 0) + len(self.record['returns']))          # the return was a repair round of the build

    def _versions(self, core, result, repo: dict, report):
        if int(result.repair_rounds or 0) >= int(core.max_repair_rounds):
            self.record.update(status='stopped', reason='the build used all its repair rounds')
            return
        short = self._no_time(core)
        if short:
            self.record.update(status='stopped', reason=short)
            return
        found = self._found()
        adopted = self._one_return(core, result, repo, found, [], self._measures())
        self.record['status'] = 'repaired' if adopted else 'revision_rejected'
        if adopted:
            yield adopted[0], adopted[1]

    def say(self, repo: dict) -> None:
        """The customer's lines, on the behaviour row the "ready" message reads, about the version that ships (self._measures() are its chain's)."""
        from .builder import CODE_FILE
        state, row = self.stage.state, self.stage.last_behavior
        art = getattr(state, 'art', None)
        video = bool(art is not None and getattr(art, 'motions', None))
        said = lines(self._measures(), repo.get(CODE_FILE) or '', self._reading(), lang=state.lang, video=video, ball=self._ball())
        self.record['reading'] = self._reading()
        self.record['said'] = said
        got = presses(self._measures())          # for brief_judge.settle: what this step measured, and which buttons its lines are about
        self.record['pressed'] = None if got is None else len(got['buttons'])
        self.record['told_buttons'] = [] if got is None else told_buttons(got, repo.get(CODE_FILE) or '', video=video)
        if row and said:
            before = list(row.get('customer_lines') or [])
            if set(said) & _no_clip_lines(state.lang, without_clip(self._measures())):          # one line per button: ours names the motion, the video step's "shows no movement" is the same fault
                before = [x for x in before if x != GL.LINES.get(state.lang, GL.LINES['he'])['dead_button']]
            self.stage.last_behavior = dict(row, customer_lines=[*before, *(x for x in said if x not in before)])


def install(engine, *, gateway, stage) -> None:
    getattr(engine, 'core', engine).game_buttons_return = ButtonsReturn(gateway, stage)


def _stage(engine) -> ButtonsReturn | None:
    stage = getattr(getattr(engine, 'core', engine), 'game_buttons_return', None)
    return stage if isinstance(stage, ButtonsReturn) else None


def run(engine, result, *, resumed_stage: str | None = None, recovered: bool = False):
    """The worker's call after engine.build. The same object back when the flag is off for this build."""
    stage = _stage(engine)
    return stage.run(getattr(engine, 'core', engine), result, resumed_stage=resumed_stage, recovered=recovered) if stage else result


def say(engine, result) -> None:
    """Called last, when nothing changes the version any more. Never stops a delivery."""
    stage = _stage(engine)
    if stage:
        try:
            stage.say(result.repository)
        except Exception as exc:        # noqa: BLE001 -- the game passed and is delivered; a control exception goes up from _failed
            stage._failed(exc)


def evidence(engine) -> dict:
    stage = _stage(engine)
    return {'game_buttons': dict(stage.record)} if stage else {}
