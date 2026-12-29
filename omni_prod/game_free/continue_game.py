"""OMNI_GAME_CONTINUE=owner: a customer continues a game that was already built (more stages, enemies, characters, backgrounds, items or motions).
The owner 2026-12-28: "להמשיך את השלבים", "להוסיף עוד אויבים", "עוד רקעים וסרטונים חדשים"; up to 10 USD of video for each addition, his account only, an estimate before it starts.

It is a road of the game change (edit.py), in two steps that use the two answers a change already has (send, then accept):
  1. PROPOSE. The change model reads his words and either returns the changed game (a plain fix: the road of before) or {"addition": {...}}: what would be new.
     Nothing is bought. The plan is validated, an estimate is made from the configured prices, and the candidate is the SAME game plus `.omni/addition.json`.
     Accepting it is his approval of that plan and that estimate.
  2. BUILD. The app then sends the change again with the plan's digest ([[148ai-game-add:<sha256>]]). Only the NEW art is bought, through the build's own
     picture, sprite, depth and video functions and their journal. New stages are data in their own files (packs.py): the first addition with stages changes
     the code ONCE so that it reads them (its first run is compared with the game before); every later one writes only its new pack and the index. An
     addition with no new stage (an enemy, a background) is a normal change of the code. Up to packs.MAX_STAGES stages in one game.
Money: every request of his gets its own journal (plan['asked_by'], addition_id); pictures and video are held in it before each request (game_video.BuildBudgetJournal:
20 USD; the video provider's own limit 10 USD). ONE rule for what was bought:
  - an addition that FAILED, was STOPPED or whose worker was LOST: "try again with the same plan" (AGAIN) offers the same plan with a NEW estimate (what arrived is not
    bought again, what is missing is), and only his approval of it buys. It keeps the journal of the plan;
  - a candidate he REJECTED: its pictures are never used again (art_plans.standing), and its plan is not offered again;
  - a new request, also in the same words, buys new pictures, and its estimate says so when an earlier plan of this version bought some.
Rights: his exact words and every look the plan describes are judged before the estimate, and the words again before the first purchase (_may_be_made). A mark is no
request: the plan names the change that asked for it and the digest of that change's text (`asked_by`, `asked_text`), and the worker reads the words there (the_request).
Rollout: flag.continue_enabled.
Everything the version already holds stays byte for byte (_same_files). Nothing is drawn by code.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import unicodedata
from decimal import Decimal

from .. import game_layers as GL
from .. import game_motion as GM
from .. import game_moves as MV
from .. import game_studio_art as GA
from ..change_policy import ChangeAssessment
from ..attempt_ledger import TaskTaggedGateway
from ..autonomous_core import AcceptanceFailure, ExecutionReport
from ..modification_diff import diff_modification
from ..modification_engine import CandidateOutcome
from ..repository_assets import envelope, file_bytes
from ..providers.image_provider import BuildBudgetJournal, ContinuedJournal
from . import builder as B
from . import packs as PK
from . import packs_probe as PP

FILE = '.omni/addition.json'
SCHEMA = '148ai.game-addition/1'
MARK = re.compile(r'\[\[148ai-game-add:([0-9a-f]{64})\]\]')          # build the plan he approved: written by the server when he accepts a proposal
AGAIN = re.compile(r'\[\[148ai-game-add-again:([0-9a-f]{64})\]\]')          # the same plan once more: a new estimate, nothing is bought


def mark(digest: str) -> str:
    return f'[[148ai-game-add:{digest}]]'


def again_mark(digest: str) -> str:
    return f'[[148ai-game-add-again:{digest}]]'


def digest_in(followup: str | None) -> str | None:
    """The plan that a message names (either mark), or None for words."""
    text = (followup or '').strip()
    found = MARK.fullmatch(text) or AGAIN.fullmatch(text)
    return found[1] if found else None


PACK_S = 120          # one portion of stages, an estimate (the longest seen in the review's model double); the run then uses what it measures
PACK_RESERVE_S = 480  # kept after the last portion for the checks and the save of the change, so what was written is delivered
PICTURE_S, CLIP_S = 60, 180          # estimates, used only to say in the proposal how many stages will fit this time
NEW_KINDS = ('enemy', 'boss', 'npc', 'collectible', 'powerup', 'obstacle', 'prop', 'projectile', 'hero')

ASK = (' ADDITIONS. When change_request asks to ADD something the game does not have yet (more stages or levels, a new enemy, boss or character, a new background, a new item, or a new motion of a character), do NOT write code. '
       'Answer ONLY {"addition": {"summary": "one sentence in the game\'s language saying what will be added", "new_stages": <how many new game stages>, "stages_now": <how many stages the game has now>, '
       '"backgrounds": [{"about": "what the NEW background picture shows", "moving": "what moves in it, or null"}], '
       '"roles": [{"role": "new-role-name", "kind": "enemy|boss|npc|collectible|powerup|obstacle|prop|projectile|hero", "look": "what the picture shows", "human": true or false}], '
       '"motions": [{"role": "a role that exists", "motion": "walk|run|idle|jump|hit|fall|win|strike-a|strike-b|attack|special"}], '
       '"stage_changes": [{"stage": "the number of an existing stage, counted from 1", "change": "what to change in it"}], '
       '"stages_quote": "the words of change_request that ask for the new stages", "other_changes": ["the words of change_request of every OTHER thing it asks for"]}}. '
       'Every background, role, motion and stage change also has "quote". EVERY quote is copied character for character from change_request; never translate, shorten inside or invent one. '
       'Nothing he asked for is left out: what is not an addition goes to "other_changes". When you are not sure what to add or how many (for example "more stages" with no number), do not guess: answer {"addition": {"question": "ONE short question in the language of change_request"}}. '
       'A question of his, something he says NOT to do, and a change of what exists ("make stage 2 harder") are not additions. '
       'existing_art.stages is the number of background pictures the game already HAS: a new stage may use one of them, so list in "backgrounds" only NEW pictures he needs or asks for. '
       'Stages may reuse the pictures the game has: ask for a new background or role only where he asked for something new or a stage cannot be made without it. '
       '"roles" are only NEW pictures: never a role that already exists. Anything else (a bug, a change of a rule, of speed, of difficulty, of a text or of a control) is NOT an addition: return the whole game as usual.')

ADD = ('The customer approved this addition and its new pictures are made (existing_art lists every role, and the background pictures: the new ones have the highest indices of g.stage(i)). '
       'Add exactly what "approved_addition" names to current_code; new roles are drawn with g.drawSprite. Everything else stays EXACTLY as it is: the rules, controls, seeds, positions, speeds, '
       'every g.save and g.load key and the shape of what is saved, so a saved game continues. Draw no new random number (g.rand) before what was there. approved_addition: ')

CONVERT = ('The customer approved adding stages to this game. Change current_code ONCE so that later stages are data: ' + PK.CONTRACT +
           'The stages the game already has stay EXACTLY as they are: the same rules, controls, seeds, positions, speeds, the same first run, the same g.save and g.load keys and the same controls block. '
           'Set up an added stage only when the player reaches it and draw no new random number (g.rand) before that. A stage object always has "background" (the index given to g.stage(i)); enemies and items in it name a role given to g.drawSprite. '
           'Return the whole game in the same JSON shape and ALSO "builtin_stages": how many stages the code itself holds, "stage_format": the exact description of the stage object your engine reads (every field, its type and range), '
           'and "stage_example": one stage object of that format. approved_addition: ')

PACK_SYSTEM = ('You write the data of more stages for a finished game. The engine is fixed: it reads exactly the fields of "stage_format". Answer ONLY {"stages": [<exactly "count" stage objects>]}. '
               'Data only, no code. Continue from "previous": each stage different in layout and enemies and a little harder, every one possible to finish. '
               '"background" is an index from 0 to backgrounds-1; the indices in "new_backgrounds" are the pictures made for this addition. Use only the roles in "roles". All text in the language "lang".')


class Refused(RuntimeError):
    """An addition that cannot be made as asked, or whose art failed. failure_code: game_addition; the message is what the customer reads, in the game's language."""


class Missing(Refused):
    """Planned pictures the addition did not get: what is missing is never also said to be there (receipt)."""
    def __init__(self, missing: list, message: str):
        super().__init__(message)
        self.missing = missing


class Question(Refused):
    """Not a failure: one question to the customer. failure_code: game_question; the screen shows it as a question and his next message answers it."""


ASKED, ANSWERED = '[[148ai-question]] ', '[[148ai-answer]] '


def answered(earlier: str, question: str, reply: str) -> str:
    """His next message, with what he asked before and the question he answers: nothing he wrote is lost."""
    return f"{earlier}\n{ASKED}{' '.join(question.removeprefix('Question: ').split())}\n{ANSWERED}{reply}"


def own_words(followup: str) -> str:
    """The customer's own parts of a message that answers questions: what a quote may be taken from, and what the screen shows as asked."""
    return '\n'.join(line.removeprefix(ANSWERED) for line in followup.split('\n') if not line.startswith(ASKED))


def ask_for(repository: dict) -> str:
    """ASK, and what the change model cannot see in the code: the stages that are data."""
    index = PK.read(repository)
    data = '' if index is None else (f"Stages {index['builtin'] + 1} to {PK.total(repository)} are DATA and are not in current_code: a change of one of them (harder, another background, remove or add an enemy) "
                                    'is "stage_changes", never code; a new background picture it needs also goes to "backgrounds". ')
    return (ASK + data + 'When change_request holds an earlier message, "[[148ai-question]]" your question and "[[148ai-answer]]" his answer: it is one request; if the answer is about something else, '
            'do both, and quote only his words. ')


def enabled(owner: bool) -> bool:
    from .flag import continue_enabled
    return continue_enabled(owner)


def _say(lang: str, he: str, en: str, ar: str) -> str:
    return {'he': he, 'ar': ar}.get(lang, en)


def long_road(followup: str | None, account_id) -> bool:
    """The one change that gets the owner's build limits (CLAUDE.md section 6: 90 minutes) instead of a change's: an approved addition of the owner's account."""
    from ..pricing import owner_account
    return bool(MARK.fullmatch((followup or '').strip())) and enabled(owner_account(account_id))


def job_timeout(followup: str | None, account_id) -> int:
    """The queue's limit of one change."""
    from ..queueing import BUILD_JOB_TIMEOUT_SECONDS, build_job_timeout
    return build_job_timeout(account_id) if long_road(followup, account_id) else BUILD_JOB_TIMEOUT_SECONDS


# ---- what the model asked ------------------------------------------------------------------------------------------------------------------------------
class Asked(Exception):
    """The change model answered with an addition instead of the game: raised out of the engine before any code is parsed or verified."""
    def __init__(self, answer):
        super().__init__('an addition was asked')
        self.answer = answer


class Listening:
    """The change model's gateway. `asks` (the call of a change): an answer that holds "addition" and no code leaves the engine here (Asked).
    Always: the last answer that held code is kept (`last`), so the conversion's stage_format is read from the answer the game was built from."""
    def __init__(self, gateway, *, asks: bool = False):
        self.gateway, self.asks, self.last = gateway, asks, {}

    def __getattr__(self, name):
        return getattr(self.gateway, name)

    def complete_json(self, **kw):
        got = self.gateway.complete_json(**kw)
        if self.asks and isinstance(got, dict) and got.get('addition') is not None:
            asked = got['addition']
            if not got.get('code'):          # not a dict: plan_of asks him, nothing crashes
                raise Asked(asked if isinstance(asked, dict) else {})
            if isinstance(asked, dict) and asked:          # the code AND an addition: it is proposed, and his message goes with it, so nothing is dropped
                raise Asked({**asked, 'code_too': True})
        if isinstance(got, dict) and got.get('code'):
            self.last = {**self.last, **got}
        return got


def _lines_of(value, lang: str) -> list:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
        raise Question(_unsettled(lang))
    return value


def _unsettled(lang: str) -> str:
    return _say(lang, 'לא הייתי בטוח מה להוסיף. מה בדיוק להוסיף, וכמה? לא נקנה דבר.', 'I was not sure what to add. What exactly should be added, and how many? Nothing was bought.',
                'لم أكن متأكداً مما يجب إضافته. ماذا بالضبط يجب إضافته، وكم؟ لم يتم شراء أي شيء.')


# A quote may differ from his words only in the style of a dash or a quote mark, in letter case and in Hebrew or Arabic vowel points.
_MARKS = str.maketrans({**{c: '"' for c in '\'"`\u00b4\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u201f\u00ab\u00bb\u2039\u203a\u05f3\u05f4\u2032\u2033'},
                        **{c: '-' for c in '\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u05be'}})


def _plain_text(text: str) -> str:
    bare = ''.join(c for c in text.translate(_MARKS) if not (('\u0591' <= c <= '\u05c7' and unicodedata.category(c) == 'Mn') or '\u064b' <= c <= '\u065f' or c == '\u0670'))
    return ' '.join(bare.casefold().split())


def uncovered(followup: str, quotes: list) -> list[str]:
    """The parts of his message that no item of the plan quotes (two words or more, as he wrote them). Position only: no word is read for its meaning."""
    words = own_words(followup).split()
    plain = [_plain_text(w) for w in words]
    said, at = ' '.join(plain), []
    for i, w in enumerate(plain):
        at += [i] * (len(w) + 1)
    covered = set()
    for quote in (_plain_text(q) for q in quotes):
        start = said.find(quote) if quote else -1
        while start >= 0:
            covered |= set(at[start:start + len(quote)])
            start = said.find(quote, start + 1)
    out, run = [], []
    for i, word in enumerate([*words, None]):
        if word is not None and i not in covered:
            run.append(word)
            continue
        if sum(1 for w in run if any(c.isalnum() for c in w)) >= 2:
            out.append(' '.join(run).strip(' .,;:!?\u060c\u061f-'))
        run = []
    return out


class Plain(Exception):
    """The model called it an addition but names nothing new, only other changes: it is a change of the game, on the road of before."""


def _quotes(answer: dict, followup: str, lang: str) -> list[str]:
    """Every part of the answer quotes his message (spaces, the style of dashes and quote marks, letter case and vowel points aside), or nothing is offered
    and he is asked once. Code reads no meaning from the words: it only checks that the model's quotes are his. Returns the other things he asked for."""
    said = _plain_text(own_words(followup))
    other = answer.get('other_changes') or []
    items = [x for key in ('backgrounds', 'roles', 'motions', 'stage_changes') for x in _lines_of(answer.get(key), lang)]
    quotes = [x.get('quote') for x in items] + ([answer.get('stages_quote')] if answer.get('new_stages') else []) + other
    if not all(isinstance(q, str) and _plain_text(q) and _plain_text(q) in said for q in quotes):
        raise Question(_unsettled(lang))
    if answer.get('code_too') and not other:          # the model also changed the code and named no other change: his whole message goes along
        return [' '.join(own_words(followup).split())]
    return list(other)


def _stage_changes(answer: dict, repository: dict, also: list, lang: str) -> list:
    """The changes of stages that are data (in packs): [{'stage', 'change'}]. A change of a stage that the code holds joins the other changes of the message
    (`also`), by its number alone."""
    index, total, out = PK.read(repository), PK.total(repository), {}
    for x in _lines_of(answer.get('stage_changes'), lang):
        stage, change = x.get('stage'), x.get('change')
        if isinstance(stage, bool) or not isinstance(stage, int) or not isinstance(change, str) or not change.strip():
            raise Question(_say(lang, 'איזה שלב לשנות, ומה לשנות בו?', 'Which stage should change, and what in it?', 'أي مرحلة نغيّر، وماذا فيها؟'))
        if index is None or 1 <= stage <= index['builtin']:
            also.append(x['quote'])
        elif not 1 <= stage <= total:
            raise Question(_say(lang, f'אין שלב {stage}: במשחק {total} שלבים. איזה שלב לשנות?', f'There is no stage {stage}: the game has {total}. Which stage should change?',
                                f'لا توجد مرحلة {stage}: في اللعبة {total}. أي مرحلة؟'))
        else:
            out[stage] = f"{out[stage]}; {change.strip()[:300]}" if stage in out else change.strip()[:300]
    return [{'stage': k, 'change': v} for k, v in sorted(out.items())]


def plan_of(answer: dict, repository: dict, state, followup: str) -> dict:
    """The validated plan: what is new, and the motions that will be asked. Refused when it names something that exists, something unknown, or passes MAX_STAGES.
    An answer of the wrong shape is a question to him, never a crash."""
    if not answer:
        raise Question(_unsettled(state.lang))
    try:
        return _plan(answer, repository, state, followup)
    except (TypeError, AttributeError, KeyError, ValueError) as exc:
        logging.getLogger(__name__).warning('GAME_ADDITION_MALFORMED: %s: %s', type(exc).__name__, str(exc)[:300])
        raise Question(_unsettled(state.lang)) from exc


def _plan(answer: dict, repository: dict, state, followup: str) -> dict:
    lang = state.lang
    question = answer.get('question')
    if isinstance(question, str) and question.strip():          # the model is not sure: its one question is what he reads
        raise Question(' '.join(question.split())[:300])
    also = _quotes(answer, followup, lang)
    art = B.art_paths(repository)
    have = set(art['sprites']) | ({'hero'} if art['hero'] else set())
    stages, now = answer.get('new_stages') or 0, PK.total(repository) or answer.get('stages_now')
    if isinstance(stages, bool) or not isinstance(stages, int) or stages < 0 or (stages and (isinstance(now, bool) or not isinstance(now, int) or now < 1)):
        raise Question(_say(lang, 'כמה שלבים להוסיף?', 'How many stages should be added?', 'كم مرحلة نضيف؟'))
    if stages and now + stages > PK.MAX_STAGES:
        raise Refused(_say(lang, f'משחק מחזיק עד {PK.MAX_STAGES} שלבים. יש בו {now}, אז אפשר להוסיף עוד {max(0, PK.MAX_STAGES - now)}. לא נקנה דבר.',
                           f'A game holds up to {PK.MAX_STAGES} stages. This one has {now}, so {max(0, PK.MAX_STAGES - now)} more can be added. Nothing was bought.',
                           f'تتسع اللعبة لما يصل إلى {PK.MAX_STAGES} مرحلة. فيها الآن {now}، لذلك يمكن إضافة {max(0, PK.MAX_STAGES - now)} فقط. لم يتم شراء أي شيء.'))
    backgrounds = []
    for x in _lines_of(answer.get('backgrounds'), lang):
        about, moving = x.get('about'), x.get('moving')
        if not isinstance(about, str) or not about.strip():
            raise Question(_say(lang, 'מה יהיה ברקע החדש?', 'What should the new background show?', 'ماذا تظهر الخلفية الجديدة؟'))
        backgrounds.append({'about': about.strip()[:300], 'moving': moving.strip()[:200] if isinstance(moving, str) and moving.strip() else None})
    raw_roles = _lines_of(answer.get('roles'), lang)
    roles, problems = GA.parse_sprites([{k: x.get(k) for k in ('role', 'kind', 'look')} for x in raw_roles], (), plan=True)
    there = [r['role'] for r in roles if r['role'] in have]
    if there:
        raise Refused(_say(lang, f"כבר קיים במשחק: {', '.join(there)}. אם התכוונתם לדמות חדשה, כתבו במה היא שונה. לא נקנה דבר.",
                           f"Already in the game (already exists): {', '.join(there)}. If you meant a new one, say how it differs. Nothing was bought.",
                           f"موجود بالفعل في اللعبة: {', '.join(there)}. إن قصدتم شخصية جديدة فاذكروا ما يميزها. لم يتم شراء أي شيء."))
    problems += [f"kind {r['kind']!r} cannot be added" for r in roles if r['kind'] not in NEW_KINDS]
    if problems:
        logging.getLogger(__name__).warning('GAME_ADDITION_ROLES_REFUSED: %s', '; '.join(problems)[:300])
        raise Question(_unsettled(lang))
    asked_motions = _lines_of(answer.get('motions'), lang)
    report = json.loads(repository[B.NOTES_FILE]).get('generated_art') or {}
    motions, characters, impossible, never = [], {}, [], []
    if 'video' not in report:          # said to him, never dropped in silence and never called "already there"
        impossible = [[str(x.get('role')), str(x.get('motion'))] for x in asked_motions]
    else:                  # a game made without video gets none added (builder.restore_state)
        video = report['video']
        genre = video.get('genre') or 'action'
        characters = MV.parse_characters(raw_roles)
        rep = {**report, 'characters': {**(report.get('characters') or {}), **characters}}          # what draw_videos will read: a motion it would not ask for is not promised
        rows = {r['role']: r for r in report.get('roles', [])}
        motions = [[r['role'], m] for r in roles for m in MV.wanted(rep, r['role'], r['kind'], genre)]
        made = art.get('motions') or {}
        for x in asked_motions:
            role, motion = x.get('role'), x.get('motion')
            if role not in have or motion not in GM.MOTION_RANK and motion not in MV.EXTRA and motion not in ('run', 'walk', 'idle'):
                raise Refused(_say(lang, f'אי אפשר להוסיף את התנועה {motion!r} לדמות {role!r}. לא נקנה דבר.', f'The motion {motion!r} cannot be added to {role!r}. Nothing was bought.', f'لا يمكن إضافة الحركة {motion!r} إلى {role!r}. لم يتم شراء أي شيء.'))
            if motion in (made.get(role) or {}) or [role, motion] in motions + never:
                continue
            row = rows.get(role) or {}
            photo = row.get('from_photo') is True or bool(art['hero']) and (art['sprites'].get(role) in (None, art['hero']) or row.get('from_photo') is not False)          # draw_videos: no clip of a person of a photo without a consent
            (never if photo or motion not in MV.wanted(rep, role, row.get('kind'), genre) else motions).append([role, motion])
    edits = _stage_changes(answer, repository, also, lang)
    plan = {'stage_edits': edits, 'of': hashlib.sha256(repository[B.CODE_FILE].encode('utf-8')).hexdigest(), 'summary': str(answer.get('summary') or '')[:400], 'new_stages': stages,
            'backgrounds': backgrounds, 'roles': roles, 'characters': characters, 'motions': motions, 'also': also, 'impossible': impossible, 'never': never,
            'message': ' '.join(own_words(followup).split()),
            'quotes': [q for q in [answer.get('stages_quote') if stages else None, *(x.get('quote') for key in ('backgrounds', 'roles', 'motions', 'stage_changes') for x in answer.get(key) or [])] if q]}
    if not (stages or backgrounds or roles or motions or edits):
        if impossible:
            raise Refused(_say(lang, 'המשחק נבנה בלי וידאו, ולכן אי אפשר להוסיף לו תנועות. לא נקנה דבר, והמשחק כמו שהיה.' + (' שלחו את השינוי האחר בנפרד.' if also else ''),
                               'This game was made without video, so no motion can be added to it. Nothing was bought and the game is as it was.' + (' Send the other change on its own.' if also else ''),
                               'صُنعت هذه اللعبة بدون فيديو، لذلك لا يمكن إضافة حركات إليها. لم يتم شراء أي شيء واللعبة كما كانت.' + (' أرسلوا التغيير الآخر وحده.' if also else '')))
        if never:
            which = _pairs(never)
            raise Refused(_say(lang, f'התנועות האלה לא נעשות לדמות או לחפץ מהסוג הזה: {which}. לא נקנה דבר, והמשחק כמו שהיה.' + (' שלחו את השינוי האחר בנפרד.' if also else ''),
                               f'These motions are not made for this kind of character or item: {which}. Nothing was bought and the game is as it was.' + (' Send the other change on its own.' if also else ''),
                               f'هذه الحركات لا تُصنع لهذا النوع من الشخصيات أو العناصر: {which}. لم يتم شراء أي شيء واللعبة كما كانت.' + (' أرسلوا التغيير الآخر وحده.' if also else '')))
        if also:
            raise Plain()
        raise Refused(_say(lang, 'כל מה שביקשתם כבר קיים במשחק. לא נקנה דבר.', 'Everything you asked for is already in the game. Nothing was bought.', 'كل ما طلبتموه موجود بالفعل في اللعبة. لم يتم شراء أي شيء.'))
    return plan


def _pairs(motions: list) -> str:
    return ', '.join(f'{r}/{m}' for r, m in motions)


def text_digest(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def the_request(request: dict, repository: dict, get_request, *, owner: bool) -> dict:
    """The row the worker took, with 'words': what the customer wrote. An ordinary change: its own text. A mark (an approved addition, or the same plan once more) is not a
    request: its words are the ones of the change that asked for the plan (`asked_by`), taken only when that row is of the same project and account and its text is the text
    the plan was made from (`asked_text`); the rights evidence of that row comes with its text, never alone. Refused, with nothing asked of a model, when it is not, and
    when the flag is off here: a mark is never read as words."""
    digest = digest_in(request['followup'])
    if digest is None:
        return {**request, 'words': request['followup']}
    lang = json.loads(repository.get(B.NOTES_FILE) or '{}').get('lang') or 'he'
    if not enabled(owner):
        logging.getLogger(__name__).error('GAME_ADDITION_FLAG_OFF_ON_THE_WORKER project %s: OMNI_GAME_CONTINUE is off here; the addition was not started', request.get('project_id'))
        off = Refused(_say(lang, 'התוספת לא התחילה: ההוספה למשחק כבויה כרגע בשרת הבנייה. לא נבנה ולא נקנה דבר, והתוכנית נשמרה. נסו שוב מאוחר יותר.',
                           'The addition was not started: adding to a game is turned off on the build server right now. Nothing was built or bought, and the plan is kept. Try again later.',
                           'لم تبدأ الإضافة: الإضافة إلى الألعاب متوقفة حالياً على خادم البناء. لم يُبنَ ولم يُشترَ أي شيء، والخطة محفوظة. حاولوا لاحقاً.'))
        off.addition_ending = {'lines': [str(off)], 'again': digest}
        raise off
    plan = _approved(repository, digest, lang)['plan']
    try:
        row = get_request(plan['asked_by'])
    except KeyError:
        row = None
    if (row is None or row['project_id'] != request['project_id'] or row['user_id'] != request['user_id'] or digest_in(row['followup']) is not None
            or text_digest(row['followup']) != plan.get('asked_text')):
        logging.getLogger(__name__).error('GAME_ADDITION_REQUEST_NOT_FOUND project %s plan %s asked_by %s', request.get('project_id'), digest, plan.get('asked_by'))
        raise Refused(_say(lang, 'לא מצאנו את הבקשה שהתוכנית הזאת נעשתה ממנה, ולכן לא התחלנו. בקשו שוב את התוספת. לא נקנה דבר.',
                           'The request this plan was made from was not found, so nothing was started. Ask for the addition again. Nothing was bought.',
                           'لم نجد الطلب الذي وُضعت منه هذه الخطة، لذلك لم نبدأ. اطلبوا الإضافة مرة أخرى. لم يتم شراء أي شيء.'))
    evidence = list(row.get('rights_evidence') or ())
    return {**request, 'words': row['followup'], 'rights_evidence': [*evidence, *(x for x in request.get('rights_evidence') or () if x not in evidence)]}


def _his_words(engine, plan: dict, lang: str) -> str:
    """The words behind an approved plan, as the_request read them. Without them nothing is judged, so nothing is built."""
    if not isinstance(engine.words, str) or text_digest(engine.words) != plan.get('asked_text'):
        raise Refused(_say(lang, 'הבקשה שהתוכנית הזאת נעשתה ממנה לא הגיעה לבנייה. בקשו שוב את התוספת. לא נקנה דבר.', 'The request this plan was made from did not reach the build. Ask for the addition again. Nothing was bought.',
                           'لم يصل إلى البناء الطلب الذي وُضعت منه هذه الخطة. اطلبوا الإضافة مرة أخرى. لم يتم شراء أي شيء.'))
    return engine.words


def _may_be_made(engine, words: str, plan: dict, lang: str, *, target_markets, rights_evidence) -> None:
    """The rights gate, before any money: his exact words, and each thing the model planned to draw or change, by the engine that judges the version at the end. Refused in plain
    words, with what to change, and never with an offer to try the same plan again. A look is refused for a name the engine knows (LEGAL_REVIEW_REQUIRED), not for its general
    "like ..." pattern: the look is the model's sentence ("eyes like lanterns"), and he could not repair it."""
    moves = [(role, m['what']) for role, c in plan['characters'].items() for m in c.get('moves') or [] if m.get('what')]
    looks = [*((_say(lang, 'רקע חדש', 'a new background', 'خلفية جديدة'), t) for b in plan['backgrounds'] for t in (b['about'], b['moving']) if t),
             *((r['role'], f"{r['role'].replace('-', ' ')}: {r.get('look') or ''}") for r in plan['roles']), *moves,
             *((_say(lang, f"שלב {e['stage']}", f"stage {e['stage']}", f"المرحلة {e['stage']}"), e['change']) for e in plan['stage_edits'])]
    settled = getattr(engine.gates.rights, 'undecided', None)          # rights_product.RecordedRights: the decision recorded for his words holds for what is planned from them
    if callable(settled):
        looks = [(name, settled(text)) for name, text in looks]
    for name, text in [(None, words), *((name, f'In this game: {text}') for name, text in looks)]:          # a look says nowhere that it is of a game, and the engine asks
        got = engine.gates.rights.assess(text, target_markets=target_markets, evidence=rights_evidence)
        if got.publish_allowed or name is not None and getattr(got.status, 'value', got.status) != 'LEGAL_REVIEW_REQUIRED':
            continue
        said = ', '.join(dict.fromkeys(f'"{f.subject}"' for f in getattr(got, 'findings', ()) if f.evidence_required and (name is None or getattr(f.risk, 'value', f.risk) == 'high'))) or '?'
        logging.getLogger(__name__).warning('GAME_ADDITION_RIGHTS_REFUSED %s: %s', 'the plan' if name else 'the request', said[:300])
        if name is None:
            raise Refused(_say(lang, f'לא התחלנו ולא נקנה דבר, כי הבקשה מזכירה {said}, וזה שייך למישהו אחר. מחקו את זה מהבקשה, תארו במילים שלכם איך זה נראה ומה זה עושה, ושלחו שוב.',
                               f'Nothing was started and nothing was bought, because the request mentions {said}, which belongs to someone else. Take it out, describe in your own words how it looks and what it does, and send again.',
                               f'لم نبدأ ولم يتم شراء أي شيء، لأن الطلب يذكر {said}، وهذا ملك لشخص آخر. احذفوه من الطلب، وصفوا بكلماتكم كيف يبدو وماذا يفعل، ثم أرسلوا مرة أخرى.'))
        raise Refused(_say(lang, f'לא התחלנו ולא נקנה דבר, כי בתוכנית שהכנו התיאור של "{name}" מזכיר {said}, וזה שייך למישהו אחר. כתבו את הבקשה שוב ותארו את "{name}" במילים שלכם: איך זה נראה ומה זה עושה.',
                           f'Nothing was started and nothing was bought, because in the plan we made the description of "{name}" mentions {said}, which belongs to someone else. Write the request again and describe "{name}" in your own words: how it looks and what it does.',
                           f'لم نبدأ ولم يتم شراء أي شيء، لأن وصف "{name}" في الخطة التي أعددناها يذكر {said}، وهذا ملك لشخص آخر. اكتبوا الطلب مرة أخرى وصفوا "{name}" بكلماتكم: كيف يبدو وماذا يفعل.'))


def digest_of(plan: dict) -> str:
    return hashlib.sha256(json.dumps(plan, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def addition_id(repository: dict, plan: dict) -> str:
    """The build id of the journal, the pictures and the video of THIS plan on THIS version. `asked_by` is the change that proposed the plan: the plan offered again
    keeps it (so nothing that arrived is paid twice), and every new request has its own (so a picture he rejected never comes back, also in the same words)."""
    art = json.dumps([plan['asked_by'], plan['backgrounds'], [[r['role'], r.get('kind'), r.get('look')] for r in plan['roles']], plan['motions']], ensure_ascii=False, sort_keys=True)
    text = '\x00'.join([*(repository.get(p) or '' for p in (B.CODE_FILE, B.ART_FILE, PK.INDEX)), art])
    return 'gadd-' + hashlib.sha256(text.encode('utf-8')).hexdigest()[:32]


# ---- what a plan bought ---------------------------------------------------------------------------------------------------------------------------------
NOTHING = {'pictures': frozenset(), 'unanswered': (), 'clips': {}, 'requests': 0, 'usd': Decimal('0'), 'video_usd': Decimal('0')}


def purchases(journal, build_id: str) -> dict:
    """What the journal of one addition holds, each request once: 'pictures' (the key roles whose picture arrived and is stored), 'unanswered' (the key role of every
    picture request that ended with no answer), 'clips' {name: did its file arrive}, 'requests' (picture requests), 'usd' and 'video_usd'."""
    from ..game_video import video_prefix
    art, video = GA.art_prefix(build_id), video_prefix(build_id)
    pictures, unanswered, clips, requests, video_usd = set(), [], {}, 0, Decimal('0')
    for key in sorted(journal.keys_with_prefix(art)):
        requests += 1
        role = key[len(art):].rsplit(':', 1)[0].removesuffix(GA.NEW_KEY)
        row = journal.row(key)
        if row is not None and row.provider_task_id:          # written after the picture was stored (google_image.submit)
            pictures.add(role)
        else:
            unanswered.append(role)
    for key in sorted(journal.keys_with_prefix(video)):
        name, _, usd = key.partition(BuildBudgetJournal.MARK)
        clips[name[len(video):]] = journal.clip_arrived(name, journal.row(key))
        video_usd += Decimal(usd)
    return {'pictures': frozenset(pictures), 'unanswered': tuple(unanswered), 'clips': clips, 'requests': requests, 'usd': journal.spent_usd(), 'video_usd': video_usd}


def left_to_buy(plan: dict, repository: dict, owner: bool, got: dict) -> dict:
    """The parts of the plan that no stored picture and no ordered clip covers: {'backgrounds', 'layers', 'roles', 'motions', 'loops'}, how many of each."""
    have = len(B.art_paths(repository)['stages'])
    numbers = [have + i + 1 for i in range(len(plan['backgrounds']))]
    has_video = 'video' in (json.loads(repository[B.NOTES_FILE]).get('generated_art') or {})
    return {'backgrounds': sum(f'stage-{n}' not in got['pictures'] for n in numbers),
            'layers': sum(f'layer-{n}-{x}' not in got['pictures'] for n in numbers for x in GL.LAYERS) if _has_layers(repository, owner) else 0,
            'roles': sum(f"sprite-{r['role']}" not in got['pictures'] for r in plan['roles']),
            'motions': sum(GM._role_name(role, motion) not in got['clips'] for role, motion in plan['motions']),
            'loops': sum(bool(b['moving']) and GM._role_name('stage', n - 1, 'loop') not in got['clips'] for n, b in zip(numbers, plan['backgrounds'])) if has_video else 0}


# ---- the room and the money -----------------------------------------------------------------------------------------------------------------------------
def _has_layers(repository: dict, owner: bool) -> bool:
    from .flag import depth_enabled
    return depth_enabled(owner) and bool(B.art_paths(repository).get('layers'))


def room(repository: dict, plan: dict, owner: bool) -> tuple[int, int, int]:
    """(characters the new art may take at its largest, characters left in the game's files, how many more backgrounds of this kind fit). The ceiling is
    the build's own (flag.repo_chars) less the reserve for the page and the server."""
    from .flag import clips_enabled, repo_chars
    left = repo_chars(owner) - GM.RESERVE_CHARS - sum(map(len, repository.values()))
    motion = GM.worst_case_chars(1, 0) + (GA.chars_of(GM.CLIP_MAX_BYTES) if clips_enabled(owner) else 0)
    layers = len(GL.LAYERS) * GA.chars_of(GL.MAX_BYTES) if _has_layers(repository, owner) else 0
    one_background = GA.chars_of(GA.MAX_IMAGE_BYTES) + layers
    loops = sum(GM.worst_case_chars(0, 1) for b in plan['backgrounds'] if b['moving'])
    others = len(plan['roles']) * GA.chars_of(GA.MAX_SPRITE_BYTES) + len(plan['motions']) * motion
    need = len(plan['backgrounds']) * one_background + loops + others
    moving = GM.worst_case_chars(0, 1) if any(b['moving'] for b in plan['backgrounds']) else 0
    return need, left, max(0, (left - others) // (one_background + moving))


def prices(env) -> dict:
    """The configured prices one estimate is made of; a missing one is None, never a guess."""
    from ..providers import google_image, venice_video
    from ..providers.google_video import PRICES
    from ..game_video import video_resolution
    venice = str(env.get('OMNI_MEDIA_PROVIDER_VIDEO', '')).strip() == venice_video.NAME
    asked = str(env.get('OMNI_GAME_VIDEO_RESOLUTION') or '').strip().lower()
    google = PRICES[asked if asked in PRICES else video_resolution({})].usd_per_second
    clip = venice_video.USD_PER_SECOND * venice_video.SECONDS if venice else google * 3
    return {'picture': google_image.price(env), 'sprite': google_image.transparent_price(env), 'clip': Decimal(clip), 'loop': Decimal(google) * 8,
            'video_cap': venice_video.TRIAL_MAX_USD if venice else None, 'model': venice_video.MODEL if venice else 'Google'}


def _unit(p: dict) -> Decimal:
    """What the journal counts for any picture (game_video.budget_journal)."""
    return max((x for x in (p['picture'], p['sprite']) if x is not None), default=Decimal('0'))


def estimate(plan: dict, repository: dict, owner: bool, env, *, got: dict = NOTHING) -> dict:
    """{'total', 'video', 'pictures', 'lines'} of what is LEFT to buy for this plan; raises Refused when a price is not configured (no estimate, so nothing is offered).
    `got`: what an earlier attempt of the same plan bought (purchases). A picture of it that ended without an answer is asked once more, and he is told it may be charged twice."""
    from ..game_video import MAX_BUILD_USD
    p = prices(env)
    lang = json.loads(repository[B.NOTES_FILE]).get('lang') or 'he'
    if (plan['backgrounds'] and p['picture'] is None) or (plan['roles'] and p['sprite'] is None):
        raise Refused(_say(lang, 'אין מחיר מוגדר לתמונה, ולכן אי אפשר לתת הערכה. לא נקנה דבר.', 'No picture price is configured, so no estimate can be given. Nothing was bought.',
                           'لا يوجد سعر محدد للصورة، لذلك لا يمكن تقديم تقدير. لم يتم شراء أي شيء.'))
    left = left_to_buy(plan, repository, owner, got)
    backgrounds, layers, roles, clips, loops = (left[k] for k in ('backgrounds', 'layers', 'roles', 'motions', 'loops'))
    unit = _unit(p)
    pictures = (backgrounds + layers + roles) * unit
    has_video = 'video' in (json.loads(repository[B.NOTES_FILE]).get('generated_art') or {})
    video = clips * p['clip'] + loops * p['loop']
    if p['video_cap'] is not None:
        video = min(video, max(Decimal('0'), p['video_cap'] - got['video_usd']))
    total = pictures + video
    if got['usd'] + total > MAX_BUILD_USD:
        raise Refused(_say(lang, f'התוספת הזאת גדולה מהתקרה של {MAX_BUILD_USD}$. בקשו פחות בפעם אחת. לא נקנה דבר.', f'This addition is over the {MAX_BUILD_USD} USD cap. Ask for less at a time. Nothing was bought.',
                           f'هذه الإضافة تتجاوز السقف البالغ {MAX_BUILD_USD}$. اطلبوا أقل في كل مرة. لم يتم شراء أي شيء.'))
    cap = p['video_cap']
    lines = [_say(lang, f"שלבים: {plan['new_stages']} נכתבים כנתונים, בלי עלות תמונה מעבר למה שלמטה.", f"Stages: {plan['new_stages']}, written as data, no picture price beyond what is below.",
                  f"المراحل: {plan['new_stages']} تُكتب كبيانات، بدون تكلفة صور تتجاوز ما هو مذكور أدناه."),
             _say(lang, f"תמונות (הערכה): ({backgrounds} רקעים + {layers} שכבות עומק + {roles} דמויות/חפצים) × {unit}$ = {pictures}$",
                  f"Pictures (estimate): ({backgrounds} backgrounds + {layers} depth layers + {roles} characters/items) x {unit} USD = {pictures} USD",
                  f"الصور (تقدير): ({backgrounds} خلفيات + {layers} طبقات عمق + {roles} شخصيات/عناصر) × {unit}$ = {pictures}$"),
             _say(lang, f"וידאו (הערכה): {clips} תנועות × {p['clip']}$ ועוד {loops} רקעים נעים × {p['loop']}$ = {video}$" + (f" (תקרה לתוספת: {cap}$; מה שמעבר לה לא ייקנה)" if cap is not None else ''),
                  f"Video (estimate): {clips} motions x {p['clip']} USD and {loops} moving backgrounds x {p['loop']} USD = {video} USD" + (f" (cap of one addition: {cap} USD; nothing is bought past it)" if cap is not None else ''),
                  f"الفيديو (تقدير): {clips} حركات × {p['clip']}$ و {loops} خلفيات متحركة × {p['loop']}$ = {video}$" + (f" (سقف الإضافة الواحدة: {cap}$، ولا يُشترى شيء بعده)" if cap is not None else '')),
             _say(lang, f'סה"כ הערכה: {total}$. הבסיס: המחירים המוגדרים במערכת, לא מדידה; לא כולל את שיחות המודל שכותב את הקוד. זו גם התקרה: על תמונות ווידאו לא יוצא יותר מזה. שום דבר לא נקנה לפני שתאשרו.',
                  f'Total, an estimate (הערכה): {total} USD. Basis: the configured prices, not a measurement; the calls of the code-writing model are not included. It is also the limit: no more than this is spent on pictures and video. Nothing is bought before you approve.',
                  f'المجموع، تقدير: {total}$. الأساس: الأسعار المعرّفة في النظام وليس قياساً، ولا يشمل استدعاءات النموذج الذي يكتب الشيفرة. وهو أيضاً الحد الأقصى للإنفاق على الصور والفيديو. لا يُشترى أي شيء قبل موافقتكم.')]
    unknown = len(set(got['unanswered']) - got['pictures'])
    if unknown:
        lines.append(_say(lang, f'{unknown} בקשות תמונה מניסיון קודם הסתיימו בלי תשובה, ואולי כבר חויבו (עד {unknown * unit}$, הערכה). אישור ישלח אותן שוב, ולכן ייתכן חיוב כפול עליהן.',
                          f'{unknown} picture requests of an earlier attempt ended without an answer and may already have been charged (up to {unknown * unit} USD, an estimate). Approving sends them again, so they may be charged twice.',
                          f'{unknown} من طلبات الصور في محاولة سابقة انتهت بدون رد وربما تم تحصيل ثمنها (حتى {unknown * unit}$، تقدير). الموافقة ترسلها مرة أخرى، لذلك قد يُحصَّل ثمنها مرتين.'))
    if plan['motions'] == [] and plan['roles'] and not has_video:
        lines.append(_say(lang, 'המשחק נבנה בלי וידאו, ולכן התוספת תהיה תמונות בלבד.', 'The game was made without video, so the addition is pictures only.', 'صُنعت اللعبة بدون فيديو، لذلك تقتصر الإضافة على الصور.'))
    seconds = (backgrounds + layers + roles) * PICTURE_S + (clips + loops) * CLIP_S
    from ..queueing import OWNER_BUILD_CEILING_SECONDS
    fits = max(0, int((OWNER_BUILD_CEILING_SECONDS - PACK_RESERVE_S - seconds) // PACK_S)) * PK.PORTION
    if plan['new_stages'] > fits:
        lines.append(_say(lang, f"בפעם אחת לא הכול ייכנס בזמן: הפעם ייכתבו בערך {fits} מתוך {plan['new_stages']} שלבים (הערכת זמן). אחר כך בקשו את השאר, והוא ימשיך מאותו מקום.",
                          f"Not all of it fits the time of one run: about {fits} of {plan['new_stages']} stages will be written this time (an estimate of time). Ask for the rest afterwards; it continues from there.",
                          f"لا يتسع وقت تشغيل واحد لكل ذلك: سيُكتب هذه المرة نحو {fits} من {plan['new_stages']} مرحلة (تقدير للوقت). اطلبوا الباقي بعد ذلك وسيستمر من حيث توقف."))
    return {'total': total, 'video': video, 'pictures': pictures, 'lines': lines}


# ---- what the version keeps ------------------------------------------------------------------------------------------------------------------------------
def record(repository: dict) -> dict | None:
    if FILE not in repository:
        return None
    got = json.loads(repository[FILE])
    if got.get('schema') != SCHEMA:
        raise ValueError(f'{FILE} is not of schema {SCHEMA}')
    return got


def waiting_plan(repository: dict) -> dict | None:
    """The record of a plan he approved that is not in the game yet: its build ended without a version he took, or is still running."""
    rec = record(repository)
    ok = rec is not None and rec['status'] == 'proposed' and rec['plan']['of'] == hashlib.sha256(repository[B.CODE_FILE].encode('utf-8')).hexdigest()
    return rec if ok else None


def _approved(repository: dict, digest: str, lang: str) -> dict:
    rec = waiting_plan(repository)
    if rec is None or rec['digest'] != digest:
        raise Refused(_say(lang, 'ההצעה הזאת כבר לא תקפה (המשחק השתנה או שהתוספת כבר נבנתה). בקשו שוב את התוספת. לא נקנה דבר.',
                           'This proposal no longer holds (the game changed, or the addition was built). Ask for the addition again. Nothing was bought.',
                           'هذا الاقتراح لم يعد صالحاً (تغيّرت اللعبة أو سبق تنفيذ الإضافة). اطلبوا الإضافة مرة أخرى. لم يتم شراء أي شيء.'))
    return rec


def _not_turned_down(engine, build_id: str, lang: str) -> None:
    """A version of this plan that he rejected, or that still waits for his answer, ends the plan: its pictures are used by nothing else."""
    standing = set() if engine.art_plan is None else engine.art_plan.standing(build_id)
    if 'REJECTED' in standing:
        raise Refused(_say(lang, 'דחיתם גרסה של התוכנית הזאת, ולכן התמונות שלה לא ישמשו שוב. כתבו בקשה חדשה, ותקבלו הערכה לתמונות חדשות. לא נקנה דבר.',
                           'You rejected a version of this plan, so its pictures are not used again. Write a new request and you get an estimate for new pictures. Nothing was bought.',
                           'لقد رفضتم نسخة من هذه الخطة، لذلك لن تُستخدم صورها مرة أخرى. اكتبوا طلباً جديداً وستحصلون على تقدير لصور جديدة. لم يتم شراء أي شيء.'))
    if 'READY_FOR_REVIEW' in standing:
        raise Refused(_say(lang, 'גרסה של התוכנית הזאת כבר מוכנה ומחכה להחלטה שלכם. לא נקנה דבר.', 'A version of this plan is ready and waits for your answer. Nothing was bought.',
                           'هناك نسخة جاهزة من هذه الخطة بانتظار قراركم. لم يتم شراء أي شيء.'))


def _written(plan: dict, status: str) -> str:
    return json.dumps({'schema': SCHEMA, 'digest': digest_of(plan), 'status': status, 'plan': plan}, ensure_ascii=False, indent=1) + '\n'


def _same_files(before: dict, after: dict) -> None:
    """Every picture, clip and video of the version is in the candidate byte for byte."""
    changed = sorted(p for p, c in before.items() if p.startswith('assets/') and after.get(p) != c)
    if changed:
        raise Refused(f'an addition may not change what the game already holds: {changed[:5]}')


class Outcome(CandidateOutcome):
    """CandidateOutcome with the lines the customer reads about the addition (evidence['game_addition'])."""

    def with_lines(self, **addition):
        object.__setattr__(self, 'addition', addition)
        return self

    def to_evidence_dict(self) -> dict:
        return {**super().to_evidence_dict(), 'game_addition': getattr(self, 'addition', {})}


def proposal(engine, *, spec, repository: dict, state, answer: dict, followup: str, target_markets: tuple = ('US', 'EU', 'IL'), rights_evidence: tuple = ()) -> CandidateOutcome:
    """Step 1: the candidate is the same game and the plan. Nothing is bought, nothing is billed."""
    plan = plan_of(answer, repository, state, followup)
    plan['asked_by'], plan['asked_text'] = engine.modification_id, text_digest(followup)          # the change that asked, and the exact text of its row: read again before the build (the_request)
    _may_be_made(engine, followup, plan, state.lang, target_markets=target_markets, rights_evidence=rights_evidence)
    art = B.art_paths(repository)
    if (plan['backgrounds'] or plan['roles']) and not (art['hero'] or art['stages'] or art['sprites']):
        raise Refused(_say(state.lang, 'המשחק הזה נבנה בלי תמונות שנוצרו, ולכן אי אפשר להוסיף לו ציורים באותו סגנון.', 'This game was made without generated pictures, so nothing can be added in its style.', 'صُنعت هذه اللعبة بدون صور مولدة.'))
    each = 1 + (len(GL.LAYERS) if _has_layers(repository, state.owner) else 0)          # a background and its depth layers
    asked = each * len(plan['backgrounds']) + len(plan['roles'])
    slots = GA.MAX_IMAGES - (GL.KEPT_PICTURES if each > 1 and plan['backgrounds'] else 0)          # what draw_layers leaves free
    if asked > slots:
        deep = _say(state.lang, f' (כל רקע במשחק הזה הוא {each} תמונות, עם שכבות העומק)', f' (each background of this game is {each} pictures, with its depth layers)', f' (كل خلفية في هذه اللعبة هي {each} صور مع طبقات العمق)') if each > 1 else ''
        raise Refused(_say(state.lang, f'בתוספת אחת נכנסות עד {slots} תמונות חדשות, וביקשתם {asked}{deep}. בקשו פחות בפעם אחת. לא נקנה דבר.',
                           f'One addition holds up to {slots} new pictures and you asked for {asked}{deep}. Ask for fewer at a time. Nothing was bought.',
                           f'تتسع الإضافة الواحدة لما يصل إلى {slots} صورة جديدة، وقد طلبتم {asked}{deep}. اطلبوا أقل في كل مرة. لم يتم شراء أي شيء.'))
    need, left, fit = room(repository, plan, state.owner)
    if need > left:
        raise Refused(_say(state.lang, f'המשחק כמעט מלא: יש בו מקום לעוד {fit} רקעים בלבד (ביקשתם {len(plan["backgrounds"])}). לא נקנה דבר, ומה שיש נשאר כמו שהוא.',
                           f'The game is nearly full: there is room for {fit} more backgrounds (you asked for {len(plan["backgrounds"])}). Nothing was bought and the game is as it was.',
                           f'اللعبة شبه ممتلئة: هناك مكان لـ {fit} خلفيات أخرى فقط. لم يتم شراء أي شيء.'))
    guess = estimate(plan, repository, state.owner, os.environ)
    earlier, retry = _earlier(engine, repository, state.lang)
    missed = uncovered(followup, [*plan['quotes'], *plan['also']]) if plan['quotes'] else []
    return _offer(spec, repository, plan, state.lang, guess, NOTHING, missed=missed, more=earlier, retry=retry)


def propose_again(engine, *, spec, repository: dict, state, digest: str, target_markets: tuple = ('US', 'EU', 'IL'), rights_evidence: tuple = ()) -> CandidateOutcome:
    """"Try again with the same plan": the plan he approved, whose build failed, was stopped or lost its worker, offered once more. The estimate is new: what arrived is
    named and not bought again, what is missing is priced. No model is asked and nothing is bought; accepting it is a new approval."""
    lang, plan = state.lang, dict(_approved(repository, digest, state.lang)['plan'])
    build_id = addition_id(repository, plan)
    _not_turned_down(engine, build_id, lang)
    _may_be_made(engine, _his_words(engine, plan, lang), plan, lang, target_markets=target_markets, rights_evidence=rights_evidence)
    got = dict(NOTHING) if engine.art_plan is None else engine.art_plan.purchases(build_id)
    left = left_to_buy(plan, repository, state.owner, got)
    if left['backgrounds'] + left['roles'] > GA.MAX_IMAGES - got['requests']:
        raise Refused(_say(lang, f"לתוכנית הזאת כבר נשלחו {got['requests']} בקשות תמונה מתוך {GA.MAX_IMAGES}, ולא נשאר מקום לתמונות החסרות. כתבו בקשה חדשה וקטנה יותר. לא נקנה דבר.",
                           f"This plan already sent {got['requests']} of its {GA.MAX_IMAGES} picture requests, so the missing pictures do not fit. Write a new, smaller request. Nothing was bought.",
                           f"أُرسل لهذه الخطة {got['requests']} من أصل {GA.MAX_IMAGES} طلب صورة، ولا مكان للصور الناقصة. اكتبوا طلباً جديداً أصغر. لم يتم شراء أي شيء."))
    kept = _names([*got['pictures'], *(name for name, arrived in got['clips'].items() if arrived)])
    ordered = _names(name for name, arrived in got['clips'].items() if not arrived)
    more = [_say(lang, 'זו אותה תוכנית שאישרתם, עם הערכה חדשה.', 'This is the plan you approved, with a new estimate.', 'هذه هي الخطة التي وافقتم عليها، مع تقدير جديد.'),
            _say(lang, f"כבר נקנו והגיעו, ולא ישולמו שוב: {kept or 'אין'}.", f"Already bought and arrived, not paid again: {kept or 'none'}.", f"تم شراؤها ووصلت، ولن يُدفع ثمنها مرة أخرى: {kept or 'لا شيء'}.")]
    if ordered:
        more.append(_say(lang, f'וידאו שכבר הוזמן והקובץ שלו לא הגיע (לא יוזמן שוב): {ordered}.', f'Video already ordered whose file did not arrive (not ordered again): {ordered}.',
                         f'فيديو سبق طلبه ولم يصل ملفه (لن يُطلب مرة أخرى): {ordered}.'))
    more.append(_say(lang, 'מה שנשאר לשלם מופיע כאן:', 'What is left to pay is here:', 'ما تبقى للدفع مذكور هنا:'))
    return _offer(spec, repository, plan, lang, estimate(plan, repository, state.owner, os.environ, got=got), got, missed=[], more=more, retry=None)


def _earlier(engine, repository: dict, lang: str) -> tuple[list, str | None]:
    """What a NEW request says when this version holds a plan he approved that bought something and is not in the game: (lines, the digest "try again" may use)."""
    rec = waiting_plan(repository)
    if rec is None or engine.art_plan is None:
        return [], None
    build_id = addition_id(repository, rec['plan'])
    got = engine.art_plan.purchases(build_id)
    if not got['requests'] and not got['clips']:
        return [], None
    names, standing = _names([*got['pictures'], *got['unanswered'], *got['clips']]), engine.art_plan.standing(build_id)
    if 'REJECTED' in standing:
        return [_say(lang, f'התמונות של הגרסה שדחיתם לא ישמשו כאן ({names}). הבקשה הזאת קונה תמונות חדשות, והן בהערכה.',
                     f'The pictures of the version you rejected are not used here ({names}). This request buys new ones, and they are in the estimate.',
                     f'لن تُستخدم هنا صور النسخة التي رفضتموها ({names}). هذا الطلب يشتري صوراً جديدة، وهي ضمن التقدير.')], None
    said = _say(lang, f"שימו לב: לתוספת קודמת כבר נשלחו בקשות בתשלום ({names}; {got['usd']}$, הערכה). הבקשה החדשה לא משתמשת בהן, ולכן ייתכן שתקנה שוב.",
                f"Note: paid requests were already sent for an earlier addition ({names}; {got['usd']} USD, an estimate). This new request does not use them, so it may buy again.",
                f"انتبهوا: أُرسلت بالفعل طلبات مدفوعة لإضافة سابقة ({names}؛ {got['usd']}$، تقدير). الطلب الجديد لا يستخدمها، لذلك قد يشتري مرة أخرى.")
    if 'READY_FOR_REVIEW' in standing:
        return [said], None
    return [said + _say(lang, ' כדי להשתמש בהן, לחצו במקום זה על "לנסות שוב עם אותה תוכנית". אישור של הבקשה החדשה מחליף את התוכנית הקודמת.',
                        ' To use them, press "Try again with the same plan" instead. Approving this new request replaces the earlier plan.',
                        ' لاستخدامها اضغطوا بدلاً من ذلك على "المحاولة مجدداً بالخطة نفسها". الموافقة على الطلب الجديد تستبدل الخطة السابقة.')], rec['digest']


def _names(keys) -> str:
    return ', '.join(sorted({k.removeprefix('sprite-') for k in keys}))


def _offer(spec, repository: dict, plan: dict, lang: str, guess: dict, got: dict, *, missed: list, more: list, retry: str | None) -> CandidateOutcome:
    """The proposal he reads and accepts. What the plan spent before stays in its money limit; the accepted total comes on top of it, never more."""
    plan['limit_usd'], plan['spent_before'] = str(guess['total']), str(got['usd'])
    candidate = {**repository, FILE: _written(plan, 'proposed')}
    roles = ', '.join(r['role'] for r in plan['roles'])
    cannot, never = _pairs(plan['impossible']), _pairs(plan['never'])
    lines = [plan['summary'] or _say(lang, 'תוספת למשחק', 'An addition to the game', 'إضافة إلى اللعبة'),
             _say(lang, f"שלבים חדשים: {plan['new_stages']}. רקעים חדשים: {len(plan['backgrounds'])}. דמויות וחפצים חדשים: {roles or 'אין'}.",
                  f"New stages: {plan['new_stages']}. New backgrounds: {len(plan['backgrounds'])}. New characters and items: {roles or 'none'}.",
                  f"مراحل جديدة: {plan['new_stages']}. خلفيات جديدة: {len(plan['backgrounds'])}. شخصيات وعناصر جديدة: {roles or 'لا شيء'}."),
             *([_say(lang, 'מהמילים שלכם: ', 'From your words: ', 'من كلماتكم: ') + ' | '.join(f'"{q}"' for q in dict.fromkeys(plan['quotes']))] if plan['quotes'] else []),
             *([_say(lang, 'שלבים שישתנו: ', 'Stages that will change: ', 'المراحل التي ستتغير: ') + ' | '.join(f"{e['stage']}: {e['change']}" for e in plan['stage_edits'])] if plan['stage_edits'] else []),
             *([_say(lang, 'ובאותה פעם גם: ', 'And in the same step: ', 'وفي الخطوة نفسها أيضاً: ') + ' | '.join(f'"{q}"' for q in plan['also'])] if plan['also'] else []),
             *([_say(lang, f'לא אפשרי (המשחק נבנה בלי וידאו): התנועות {cannot}. הן לא ייעשו.', f'Not possible (the game was made without video): the motions {cannot}. They will not be made.',
                     f'غير ممكن (صُنعت اللعبة بدون فيديو): الحركات {cannot}. لن تُنفَّذ.')] if cannot else []),
             *([_say(lang, f'לא נעשה לדמות או לחפץ מהסוג הזה: התנועות {never}. הן לא ייעשו ולא ישולמו.', f'Not made for this kind of character or item: the motions {never}. They will not be made or paid for.',
                     f'لا تُصنع لهذا النوع من الشخصيات أو العناصر: الحركات {never}. لن تُنفَّذ ولن يُدفع ثمنها.')] if never else []),
             *([_say(lang, 'החלקים בהודעה שלכם שאף סעיף לא מכסה: ', 'Parts of your message that no item covers: ', 'أجزاء من رسالتكم لا يغطيها أي بند: ') + ' | '.join(f'"{p}"' for p in missed)] if missed else []),
             _say(lang, 'מה שלא מופיע כאן לא ייעשה.', 'What is not listed here will not be done.', 'ما ليس مذكوراً هنا لن يُنفَّذ.'), *more, *guess['lines'],
             _say(lang, 'אישור = להתחיל. השלבים והתמונות הקיימים לא משתנים ולא משולמים שוב.', 'Approve = start. What exists does not change and is not paid again.',
                  'الموافقة = البدء. ما هو موجود لا يتغير ولا يُدفع ثمنه مرة أخرى.')]
    return Outcome('ready_for_review', ChangeAssessment('change_request', 'an addition to a game, proposed and estimated (game_free/continue_game.py): nothing was bought', (), False),
                   repository, spec, candidate, spec, 0, None, None, None, False, 'game_edit').with_lines(proposal=digest_of(plan), lines=lines, **({'again': retry} if retry else {}), **({'kept': True} if got is not NOTHING else {}))


# ---- the purchase ---------------------------------------------------------------------------------------------------------------------------------------
def _stage_pictures(state, plan: dict, *, build_id: str, english: str) -> None:
    """The new background pictures, numbered after the ones the game has, with the first one as the style reference."""
    art, provider = state.art, state.art_plan.provider
    have, total = len(art.stages), len(art.stages) + len(plan['backgrounds'])
    reference = GA.strip_photo(*art.files[art.stages[0]]) if art.stages else None
    for i, wanted in enumerate(plan['backgrounds']):
        n = have + i + 1
        role, note = f'stage-{n}', {'role': f'stage-{n}'}
        if not GA._book_room(art, provider, build_id, role, GA.chars_of(GA.MAX_IMAGE_BYTES)) or not GA._take_slot(art, provider, build_id, role):
            art.report.setdefault('failed', []).append({'role': role, 'kind': 'background', 'reason': 'no room or no picture slot left: not asked'})
            continue
        prompt = GA.stage_prompt(english, n, total, art.look) + f"\nThis stage shows: {wanted['about']}."
        if reference is not None:
            prompt += ' The attached image is an earlier stage of this same game: the same art style, line, colours and rendering, and a different place.'
        try:
            try:
                data, mime = GA._ask_retry(provider, art=art, build_id=build_id, role=role, purpose='game stage background', prompt=prompt, ratio=GA.STAGE_RATIO, photo=reference,
                                           shows_person=False, note=note, spend=art.spend, lock=art.lock)
            finally:
                GA._settle_slot(art, role, note)
            data, mime = GA._fit(data, mime, label=role)
        except Exception as exc:                                  # noqa: BLE001 -- recorded with its reason; nothing replaces the picture
            from ..verification_verdict import reraise_control
            reraise_control(exc)
            art.booked.pop(role, None)
            why = f'{type(exc).__name__}: {str(exc)[:200]}'
            art.report.setdefault('failed', []).append({'role': role, 'kind': 'background', 'reason': why})
            GA._role(art, role, 'background', reason=why, quoted=note.get('quote'))
            break                                                 # the numbers of the stages stay contiguous
        path = GA.STAGE_PATH.format(n=n, ext=GA.EXT[mime])
        art.files[path] = (data, mime)
        art.stages.append(path)
        art.booked.pop(role, None)
        GA._role(art, role, 'background', source=GA._source(provider), path=path, quoted=note.get('quote'))


def _videos(state, plan: dict, *, have_stages: int, tick, stop, time_left) -> None:
    """Exactly the planned motions and the loops of the new backgrounds: every other (role, motion) is marked done and the stages of before have nothing that moves (None), so nothing of before is asked."""
    from .flag import clips_enabled
    art, studio = state.art, state.art_plan.video
    video = art.report.get('video') or {}
    wanted = {(r, m) for r, m in plan['motions']}
    roles = set(art.sprites) | ({'hero'} if art.hero else set())
    trial = getattr(getattr(studio, 'provider', None), 'trial_motions', None) or ()
    for role in roles:
        kind = next((r.get('kind') for r in art.report.get('roles', []) if r['role'] == role), None)
        every = {*trial, *GM.DESCRIBE, *(m for by in GM.MOTIONS.values() for m in ([by] if isinstance(by, str) else by)), *MV.wanted(art.report, role, kind, video.get('genre') or 'action')}
        art.video_done |= {(role, m) for m in every if (role, m) not in wanted}
    backgrounds = [None] * have_stages + [b['moving'] for b in plan['backgrounds']]
    looks = {r['role']: r['look'] for r in plan['roles']}
    if not wanted and not any(backgrounds):
        return
    GM.draw_videos(studio, art, looks=looks, genre=video.get('genre') or 'action', motion_set=video.get('motion_set'), backgrounds=backgrounds,
                   shows_person=lambda role, kind: role in GA.drawn_from_photo(art), consent=None, held_chars=0, progress=tick, stop=stop, time_left=time_left,
                   before_asking=lambda: B._name_the_game(state), clips=clips_enabled(state.owner), chars_limit=B._repo_chars(state))


def buy(state, plan: dict, repository: dict, *, build_id: str, control=None, journal=None) -> tuple[dict, list]:
    """Step 2a: the new art, and the repository that holds it: every file of before unchanged, the new files, .omni/art.json and the design notes with the
    new rows added to the old ones. Refused (with what was bought and what is missing) when a planned picture is missing."""
    from .flag import depth_enabled
    art = state.art
    lang = state.lang
    old_art = json.loads(repository[B.ART_FILE])
    have_stages, have_sprites = len(art.stages), set(art.sprites)
    art.spend = {'quoted': Decimal('0')}          # the caps of THIS addition: its own journal counts its requests
    art.extra, art.local, art.video_seconds, art.pending, art.booked = 0, set(), 0.0, set(), {}
    art.char_room = B._repo_chars(state) - GM.RESERVE_CHARS - sum(len(v) for p, v in repository.items() if not p.startswith('assets/148ai-') or p.startswith('assets/148ai-photo'))
    provider = state.art_plan.provider
    def tick() -> None:
        if journal is not None:
            journal.raise_if_stopped()          # a stop seen at a purchase inside a step, whatever that step did with it
        if control is not None:
            _moved(control)
            control.checkpoint()
    tick()
    B._name_the_game(state)
    _stage_pictures(state, plan, build_id=build_id, english=art.english)
    tick()
    if plan['roles']:
        if plan['characters']:
            art.report['characters'] = {**(art.report.get('characters') or {}), **plan['characters']}
        hero_sprite = any(r.get('kind') == 'hero' and not r.get('from_photo') and r['role'] in art.sprites for r in art.report.get('roles', []))
        GA.draw_sprites(provider, art, build_id=build_id, sprites=plan['roles'], reference='player' if hero_sprite else 'off', consent=None,
                        characters=state.art_plan.characters, progress=tick)
    tick()
    missing = [f"stage-{have_stages + i + 1}" for i in range(len(plan['backgrounds'])) if len(art.stages) <= have_stages + i]
    missing += [r['role'] for r in plan['roles'] if r['role'] not in art.sprites]
    made = [p for p in art.stages[have_stages:]] + [art.sprites[r] for r in art.sprites if r not in have_sprites]
    if missing:
        logging.getLogger(__name__).warning('GAME_ADDITION_ART_MISSING: %s', json.dumps([f for f in art.report.get('failed', []) if f.get('role') in missing], default=str)[:600])
        raise Missing(missing, _say(lang, f"התוספת לא הושלמה. חסרות התמונות: {', '.join(missing)}. המשחק נשאר כמו שהיה.",
                           f"The addition was not completed. These pictures are missing: {', '.join(missing)}. The game is as it was.",
                           f"لم تكتمل الإضافة. الصور الناقصة: {', '.join(missing)}. اللعبة كما كانت."))
    layers_before = art.report.pop('layers', None)
    failed_before = art.report.pop('layers_failed', None)
    if layers_before is not None and depth_enabled(state.owner) and len(art.stages) > have_stages:
        GL.draw_layers(provider, art, build_id=build_id, chars_limit=B._repo_chars(state), progress=tick, stop=tick, studio=getattr(state.art_plan, 'video', None),
                       only=set(range(have_stages + 1, len(art.stages) + 1)))
    new_layers, new_failed = art.report.pop('layers', []), art.report.pop('layers_failed', [])
    if layers_before is not None:
        art.report['layers'], art.report['layers_failed'] = [*layers_before, *new_layers], [*(failed_before or []), *new_failed]
    if state.art_plan.video is not None:
        _videos(state, plan, have_stages=have_stages, tick=tick, stop=tick if control is not None else None,
                time_left=None if control is None else control.time_left)
    tick()
    files = {path: envelope(data, mime) for path, (data, mime) in art.files.items() if path not in repository}
    fresh = B.art_file(state)
    for key in ('motions', 'motions_failed', 'live', 'live_failed', 'layers', 'layers_failed'):
        if key in fresh or key in old_art:
            seen = list(old_art.get(key) or [])
            fresh[key] = seen + [x for x in fresh.get(key) or [] if x not in seen]
    rows = {r['role']: r for r in fresh['roles']}
    rows.update({r['role']: r for r in old_art.get('roles', [])})          # a row the game had stays as it was written
    fresh = {**old_art, **{k: v for k, v in fresh.items() if k not in ('quoted_usd', 'cap', 'provider')}, 'roles': list(rows.values()), 'fallbacks': [r['role'] for r in rows.values() if r.get('source') == 'fallback'],
             'dropped': [r['role'] for r in rows.values() if r.get('source') == 'dropped']}
    fresh['additions'] = [*old_art.get('additions', []), {'digest': digest_of(plan), 'pictures_quoted_usd': str(art.spend['quoted']),
                                                          'video_quoted_usd': (art.report.get('video') or {}).get('quoted_usd', '0') if state.art_plan.video is not None else '0'}]
    notes = json.loads(repository[B.NOTES_FILE])
    notes['generated_art'] = GA.public_report(art.report)
    if plan['backgrounds']:
        notes['backgrounds'] = list(notes.get('backgrounds') or [None] * have_stages)[:have_stages] + [b['moving'] for b in plan['backgrounds']]
    after = {**repository, **files, B.ART_FILE: json.dumps(fresh, ensure_ascii=False, indent=1) + '\n',
             B.NOTES_FILE: json.dumps(notes, ensure_ascii=False, indent=1) + '\n'}
    _same_files(repository, after)
    lines = [_say(lang, f'נקנו {len(made)} תמונות חדשות.', f'{len(made)} new pictures were bought.', f'عدد الصور الجديدة التي تم شراؤها: {len(made)}.')]
    lost = [[r, m] for r, m in plan['motions'] if m not in (art.motions.get(r) or {})]          # what is not there, whatever the video step reported about it
    lost += [[f'stage-{have_stages + i + 1}', 'moving'] for i, b in enumerate(plan['backgrounds']) if b['moving'] and not art.live.get(have_stages + i)]
    if lost:
        lines.append(_say(lang, f'תנועות וידאו שתוכננו ולא נעשו (במקומן התמונה עומדת): {_pairs(lost)}.', f'Planned video motions that were not made (the picture stands still instead): {_pairs(lost)}.', f'حركات فيديو كانت في الخطة ولم تُصنع (تبقى الصورة ثابتة بدلاً منها): {_pairs(lost)}.'))
    return after, lines


def _moved(control) -> None:
    """The owner's long run is stopped when nothing moves for a while (BuildControl.progress): a picture and a portion of stages are movement."""
    moved = getattr(control, 'progress', None)
    if moved is not None:
        moved()


# ---- the stages as data ---------------------------------------------------------------------------------------------------------------------------------
def write_packs(gateway, repository: dict, plan: dict, state, *, control=None) -> tuple[dict, int, str | None]:
    """The new stages, PK.PORTION at a time, each portion its own file. (repository, how many were made, why it stopped: None, 'time' or 'model'). No portion is
    started that would leave no time for the checks, so what was written is delivered; a portion that cannot be made after a correction stops the run too. The
    portions already made are kept; with none made it raises. The owner's stop is raised as it is."""
    from ..verification_verdict import reraise_control
    index = PK.read(repository)
    art = B.art_paths(repository)
    backgrounds = len(art['stages'])
    made, why = 0, None
    previous = PK.data_of(repository, index['packs'][-1]['path'])[-2:] if index['packs'] else [index['example']]
    last = PACK_S
    while made < plan['new_stages']:
        count = min(PK.PORTION, plan['new_stages'] - made)
        started = None
        if control is not None:
            control.checkpoint()
            started = control.time_left()
            if started < PACK_RESERVE_S + last:
                if not made:
                    raise Refused(_say(state.lang, 'לא נשאר זמן לכתוב שלבים בפעם הזאת. המשחק כמו שהיה.',
                                       'No time was left to write stages this time. The game is as it was.',
                                       'لم يبقَ وقت لكتابة المراحل هذه المرة. اللعبة كما كانت.'))
                why = 'time'
                break
            control.log('info', _say(state.lang, f"כותב את שלבים {made + 1}-{made + count} מתוך {plan['new_stages']}", f"Writing stages {made + 1}-{made + count} of {plan['new_stages']}",
                                     f"نكتب المراحل {made + 1}-{made + count} من {plan['new_stages']}"))
        ask = {'stage_format': index['format'], 'previous': previous, 'count': count, 'first_stage_number': PK.total(repository) + 1, 'total_after': PK.total(repository) + plan['new_stages'] - made,
               'backgrounds': backgrounds, 'new_backgrounds': list(range(backgrounds - len(plan['backgrounds']), backgrounds)), 'roles': sorted(art['sprites']),
               'request': plan['summary'], 'customer_request': state.request, 'title': state.title, 'lang': state.lang}
        try:
            got = gateway.complete_json(system=PACK_SYSTEM, user=json.dumps(ask, ensure_ascii=False))
            stages = got.get('stages') if isinstance(got, dict) else None
            problems = PK.check_stages(stages, count, backgrounds)
            if problems:
                got = gateway.complete_json(system=PACK_SYSTEM, user=json.dumps({**ask, 'your_previous_answer_was_refused': problems}, ensure_ascii=False))
                stages = got.get('stages') if isinstance(got, dict) else None
                problems = PK.check_stages(stages, count, backgrounds)
            if problems:
                raise ValueError('; '.join(problems))
        except Exception as exc:          # noqa: BLE001 -- said in the answer
            reraise_control(exc)
            logging.getLogger(__name__).warning('GAME_STAGES_NOT_WRITTEN: %s: %s', type(exc).__name__, str(exc)[:300])
            why = 'model'
            if not made:
                raise Refused(_say(state.lang, 'לא הצלחנו לכתוב את השלבים החדשים. המשחק כמו שהיה.',
                                   'The new stages could not be written. The game is as it was.',
                                   'تعذرت كتابة المراحل الجديدة. اللعبة كما كانت.')) from exc
            break
        repository, index = PK.add(repository, index, stages)
        previous, made = stages[-2:], made + count
        if control is not None:
            _moved(control)
            last = max(30, started - control.time_left())
            control.log('info', _say(state.lang, f"שלב {made} מתוך {plan['new_stages']} נכתב", f"Stage {made} of {plan['new_stages']} written", f"المرحلة {made} من {plan['new_stages']} كُتبت"))
    return repository, made, why


PACK_EDIT_SYSTEM = ('You change stages of a finished game. The engine is fixed: it reads exactly the fields of "stage_format". Each entry of "stages_now" holds one stage\'s data and the change '
                    'the customer asked for it. Answer ONLY {"stages": [<the changed stage objects, one for each entry of stages_now, in its order>]}. Data only, no code. Change only what was asked; '
                    'every stage must stay possible to finish. "background" is an index from 0 to backgrounds-1; "new_backgrounds" are pictures made for this request. Use only the roles in "roles".')


def rewrite_packs(gateway, repository: dict, plan: dict, state, *, control=None) -> tuple[dict, list, str | None]:
    """The changed stages that are data, one pack at a time: (repository, the stage numbers that changed, why one did not). Every other file, and every
    other stage of the same pack, stays byte for byte. With none changed (and no new stages to write) it raises."""
    from ..verification_verdict import reraise_control
    index, backgrounds = PK.read(repository), len(B.art_paths(repository)['stages'])
    packs, changed, why, seen, last = {}, [], None, 0, PACK_S
    for edit in plan['stage_edits']:
        packs.setdefault(PK.at(index, edit['stage'])[0], []).append(edit)
    for pack, edits in sorted(packs.items()):
        data = PK.data_of(repository, index['packs'][pack]['path'])
        if control is not None:
            control.checkpoint()
            started = control.time_left()
            if started < PACK_RESERVE_S + last:          # what is written is delivered, and the stages that did not fit are named in the answer
                why = 'time'
                break
            control.log('info', _say(state.lang, f"משנה שלב {seen + 1} מתוך {len(plan['stage_edits'])}", f"Changing stage {seen + 1} of {len(plan['stage_edits'])}",
                                     f"نغيّر المرحلة {seen + 1} من {len(plan['stage_edits'])}"))
        seen += len(edits)
        before = [data[PK.at(index, e['stage'])[1]] for e in edits]
        ask = {'stage_format': index['format'], 'stages_now': [{**e, 'data': d} for e, d in zip(edits, before)], 'backgrounds': backgrounds,
               'new_backgrounds': list(range(backgrounds - len(plan['backgrounds']), backgrounds)), 'roles': sorted(B.art_paths(repository)['sprites']), 'lang': state.lang}
        try:
            for _attempt in (1, 2):
                got = gateway.complete_json(system=PACK_EDIT_SYSTEM, user=json.dumps(ask, ensure_ascii=False))
                stages = got.get('stages') if isinstance(got, dict) else None
                problems = PK.check_stages(stages, len(edits), backgrounds)
                problems = problems or [f"stage {e['stage']} is as it was" for e, d, new in zip(edits, before, stages) if new == d]
                if not problems:
                    break
                ask = {**ask, 'your_previous_answer_was_refused': problems}
            if problems:
                raise ValueError('; '.join(problems))
        except Exception as exc:          # noqa: BLE001 -- said in the answer
            reraise_control(exc)
            logging.getLogger(__name__).warning('GAME_STAGE_NOT_CHANGED: %s: %s', type(exc).__name__, str(exc)[:300])
            why = 'model'
            continue
        for e, new in zip(edits, stages):
            data[PK.at(index, e['stage'])[1]] = new
            changed.append(e['stage'])
        repository = PK.replace(repository, index, pack, data)
        if control is not None:
            _moved(control)
            last = max(30, started - control.time_left())
    if not changed and not plan['new_stages']:
        raise Refused(_say(state.lang, 'לא הצלחנו לשנות את השלבים. המשחק כמו שהיה.', 'The stages could not be changed. The game is as it was.', 'تعذر تغيير المراحل. اللعبة كما كانت.'))
    return repository, sorted(changed), why


def bot_line(engine, repository: dict, ks: list, builtin: int, lang: str, *, control=None) -> str:
    """Whether the simple bot finished each new or changed stage. Information only: it never fails a game, and what it cannot decide is said."""
    from .probe import _bot
    if control is not None:
        control.log('info', _say(lang, f'בודק עם שחקן אוטומטי {len(ks)} שלבים', f'The test bot is checking {len(ks)} stages', f'اللاعب الآلي يفحص المراحل، وعددها: {len(ks)}'))
    try:
        rows = stages_check(played(repository), engine.sandbox, trace=False, stages=[], bot=ks, script=_bot(960, 540)).get('bot') or []
    except Exception as exc:          # noqa: BLE001 -- a check that did not run is said, never a fault of the game
        from ..verification_verdict import reraise_control
        reraise_control(exc)
        logging.getLogger(__name__).warning('GAME_STAGE_BOT_NOT_RUN: %s: %s', type(exc).__name__, str(exc)[:300])
        rows = []
    done = [builtin + r['k'] + 1 for r in rows if r.get('finished')]
    open_ = [builtin + r['k'] + 1 for r in rows if not r.get('finished')]
    skipped = [builtin + k + 1 for k in ks if k not in {r.get('k') for r in rows}]
    parts = [_say(lang, f'שחקן אוטומטי פשוט סיים את השלבים: {done or "אף אחד"}.', f'The simple test bot finished stages: {done or "none"}.', f'أنهى اللاعب الآلي البسيط المراحل: {done or "لا شيء"}.')]
    if open_:
        parts.append(_say(lang, f'לא הוכרע (הוא לא מכיר את המשחק, זה לא אומר שאי אפשר לסיים; כדאי לשחק בהם): {open_}.',
                          f'Not decided (it does not know the game; this does not mean they cannot be finished; play them): {open_}.',
                          f'لم يُحسم (اللاعب الآلي لا يعرف اللعبة، وهذا لا يعني أنه لا يمكن إنهاؤها، فالعبوها): {open_}.'))
    if skipped:
        parts.append(_say(lang, f'לא נבדקו: {skipped}.', f'Not checked: {skipped}.', f'مراحل لم تُفحص: {skipped}.'))
    return ' '.join(parts)


def stages_check(files: dict, sandbox, *, trace: bool, stages: list, bot: list = (), script: list = (), save: str | None = None) -> dict:
    """packs_probe.play in the sandbox, or here when the engine has none (tests). Many stages are played PP.PER_RUN at a time, each run within the sandbox's own limit."""
    if len(stages) > PP.PER_RUN:
        first = stages_check(files, sandbox, trace=trace, stages=stages[:PP.PER_RUN], bot=bot, script=script, save=save)
        rest = stages_check(files, sandbox, trace=False, stages=stages[PP.PER_RUN:])
        return {**first, 'stages': [*first['stages'], *rest['stages']]}
    if sandbox is None:
        return PP.play_files({p: file_bytes(p, c) for p, c in files.items()}, trace=trace, stages=stages, bot=bot, script=script, save=save)
    from pathlib import Path
    from ..browser_probe import BROWSER_PROFILE, describe_exit, probe_tail
    from ..sandbox_script import staged_script
    asked = json.dumps({'trace': trace, 'stages': list(stages), 'bot': list(bot), 'script': list(script), 'save': save})
    staged, argv = staged_script({**files, PP.ASK_FILE: asked}, 'free_game_stages', Path(PP.__file__).read_text(encoding='utf-8'), 'play')
    result = sandbox._run(staged, argv, 'free-game-stages', profile=BROWSER_PROFILE)
    lines = [x for x in str(result.get('stdout', '')).splitlines() if x.startswith(PP.PREFIX)]
    if not lines or int(result.get('returncode', 0) or 0):
        raise RuntimeError(f"NOT_RUN: the stages check returned no result ({describe_exit(result.get('returncode'))}); {probe_tail(result, 400)}")
    return json.loads(lines[-1][len(PP.PREFIX):])


def played(repository: dict) -> dict:
    """The files a browser needs: the page, the pictures and the packs."""
    return {p: c for p, c in repository.items() if p == B.PAGE_FILE or p.startswith(('assets/', 'packs/'))}


def journal_of(rows, build_id: str, limit_usd, *, store=None, env=None, asker: str | None = None):
    """The journal of one addition over the durable `rows`. `asker` (the change that builds it): a request that an earlier change sent and that ended with no
    answer is sent once more under its own row, as a continued build does (ContinuedJournal). Within one change the picture step may itself ask once more, under a new key and as a
    counted request, when the first got no answer (game_studio_art._ask_retry); both are held to the total he accepted."""
    from .. import game_video as GV
    durable = rows
    if asker:
        rows = ContinuedJournal(rows, build_id=asker, prefixes=(GA.art_prefix(build_id),))
    journal = GV.budget_journal(rows, build_id=build_id, env=os.environ if env is None else env, picture_cap=GA.MAX_IMAGES, cap_usd=limit_usd, kind=AdditionJournal)
    journal.row, journal.store = durable.find, store          # a row by its own full key, whoever asked it
    return journal


def receipt(journal, build_id: str | None, before_usd, lang: str, *, missing=(), again: bool = False, candidate: bool = False) -> dict:
    """What an addition bought, read from its journal and said at every ending (a candidate, a failure, a stop, a deadline, a lost worker): what arrived ('items') apart from
    what was sent and got no answer ('unanswered'). A picture in `missing` that did arrive could not be used, and is said so, never "kept"."""
    usd, got = Decimal('0'), NOTHING
    if journal is not None:
        try:
            got = purchases(journal, build_id)
            usd = max(Decimal('0'), got['usd'] - Decimal(before_usd))
        except Exception:          # noqa: BLE001 -- the ending itself must still be told
            logging.getLogger(__name__).warning('GAME_ADDITION_RECEIPT_UNREADABLE %s', build_id, exc_info=True)
            return {'usd': None, 'items': [], 'unanswered': [], 'text': _say(lang, 'לא הצלחנו לקרוא כרגע מה נקנה לתוספת הזאת.', 'What was bought for this addition could not be read just now.', 'تعذرت الآن قراءة ما تم شراؤه لهذه الإضافة.')}
    lost = {k if k.startswith('stage-') else f'sprite-{k}' for k in missing}
    arrived = sorted({k.removeprefix('sprite-') for k in [*(got['pictures'] - lost), *(n for n, there in got['clips'].items() if there)]})
    unanswered = sorted([k.removeprefix('sprite-') for k in got['unanswered']] + [n for n, there in got['clips'].items() if not there])
    useless = sorted(k.removeprefix('sprite-') for k in got['pictures'] & lost)
    parts = []
    if arrived:
        parts.append(_say(lang, f"תמונות ווידאו שנקנו לתוספת הזאת והגיעו: {', '.join(arrived)}.", f"Pictures and video bought for this addition that arrived: {', '.join(arrived)}.", f"الصور والفيديو التي تم شراؤها لهذه الإضافة ووصلت: {', '.join(arrived)}."))
    if unanswered:
        parts.append(_say(lang, f"בקשות שנשלחו ולא הגיעה להן תוצאה, וייתכן שחויבו: {', '.join(unanswered)}.", f"Requests that were sent and got no result, and may have been charged: {', '.join(unanswered)}.", f"طلبات أُرسلت ولم تصل نتيجتها، وربما تم تحصيل ثمنها: {', '.join(unanswered)}."))
    if useless:
        parts.append(_say(lang, f"הגיעו ואי אפשר היה להשתמש בהן: {', '.join(useless)}.", f"Arrived and could not be used: {', '.join(useless)}.", f"وصلت ولم يكن بالإمكان استخدامها: {', '.join(useless)}."))
    if not parts:
        text = _say(lang, 'לתוספת הזאת לא נקנו תמונות או וידאו (0$).', 'No picture or video was bought for this addition (0 USD).', 'لم يتم شراء أي صورة أو فيديو لهذه الإضافة (0$).')
    else:
        parts.append(_say(lang, f'העלות באישור הזה (הערכה, לפי המחירים המוגדרים): {usd}$.', f'Cost under this approval (an estimate, by the configured prices): {usd} USD.', f'التكلفة ضمن هذه الموافقة (تقدير حسب الأسعار المعرّفة): {usd}$.'))
        if again and arrived:
            parts.append(_say(lang, 'מה שהגיע ישמש רק ב"לנסות שוב עם אותה תוכנית". בקשה חדשה לא משתמשת בו, ועלולה לקנות שוב.',
                              'What arrived is used only by "Try again with the same plan". A new request does not use it and may buy again.',
                              'ما وصل يُستخدم فقط عند "المحاولة مجدداً بالخطة نفسها". الطلب الجديد لا يستخدمه وقد يشتري مرة أخرى.'))
        if candidate and arrived:
            parts.append(_say(lang, 'אם תדחו את הגרסה הזאת, הן לא ישמשו שוב, ובקשה חדשה תקנה חדשות.', 'If you reject this version they are not used again, and a new request buys new ones.',
                              'إذا رفضتم هذه النسخة فلن تُستخدم مرة أخرى، والطلب الجديد يشتري غيرها.'))
        text = ' '.join(parts)
    return {'usd': str(usd), 'items': arrived, 'unanswered': unanswered, 'text': text}


def ending_of(repository: dict, followup: str, rows, *, store=None, env=None) -> dict | None:
    """The evidence of an addition whose job ended without saying (the worker was lost): the receipt, from the version it started on and the durable journal, and the
    digest "try again with the same plan" uses. None when the change is no addition of this version's plan."""
    digest, rec = digest_in(followup), waiting_plan(repository)
    if digest is None or rec is None or rec['digest'] != digest:
        return None
    if AGAIN.fullmatch(followup.strip()):          # only the new estimate was lost: it bought nothing
        return {'again': digest}
    build_id = addition_id(repository, rec['plan'])
    lang = json.loads(repository[B.NOTES_FILE]).get('lang') or 'he'
    got = receipt(journal_of(rows, build_id, 1, store=store, env=env), build_id, rec['plan']['spent_before'], lang, again=True)
    return {'receipt': got, 'lines': [got['text']], 'again': digest}


def art_plans(gateway, *, account_id, rows, store, standing, env=None, urlopen=None):
    """build id -> the builder.ArtPlan of an addition (None when generated art is off for this account): the build's own wiring (worker_tasks.game_engine_for),
    with the journal named by the addition. `rows()` gives the durable submission journal, `standing(build id)` the statuses of the changes that built its pictures into a version."""
    def make(build_id: str, *, limit_usd, stop=None, asker: str | None = None):
        from .. import game_video as GV
        from ..game_look_choice import GAME_TRANSLATION_TOKENS
        from ..game_motion_library import Characters
        from ..image_prompt import gateway_translator
        from ..providers.image_provider import build_image_provider
        values = os.environ if env is None else env
        if not GA.art_enabled(account_id):
            return None
        journal = journal_of(rows(), build_id, limit_usd, store=store, env=values, asker=asker)
        journal.stop = stop
        with_video = GV.video_enabled(account_id, values)
        provider = build_image_provider(values, journal=journal, artifact_store=store, **({'urlopen': urlopen} if urlopen else {}))
        if provider is None:
            return None
        plan = GA.ArtPlan(provider=provider, translate=gateway_translator(gateway, max_tokens=GAME_TRANSLATION_TOKENS, policy_goes_up=True),
                          video=GV.open_studio(build_id, env=values, journal=journal, artifact_store=store, account_id=account_id) if with_video else None,
                          characters=Characters(store, account_id=account_id) if with_video and store is not None and account_id else None)
        return plan, journal

    make.purchases = lambda build_id: purchases(journal_of(rows(), build_id, 1, store=store, env=env), build_id)
    make.standing = standing
    return make


class AdditionJournal(BuildBudgetJournal):
    """The journal of one addition: every request that costs (a picture, a clip, a background loop) is begun here, so here the owner's stop and the time budget
    are asked BEFORE each purchase, and the money cap is the total he accepted. What was raised is kept and raised again on the build's own thread."""
    stop = None
    halted = None
    row = store = None          # journal_of

    def clip_arrived(self, name: str, row) -> bool:
        """The provider accepted the clip and its finished file is in the store (the providers' own manifest)."""
        if row is None or not row.provider_task_id or self.store is None:
            return False
        from ..media_store import _absent
        from ..providers.google_video import GoogleVideoProvider
        from ..providers.venice_video import NAME, VeniceVideoProvider
        provider = VeniceVideoProvider if row.provider == NAME else GoogleVideoProvider
        key = f'provider-results/{provider.folder}/' + hashlib.sha256((provider.name + '\0' + name).encode()).hexdigest() + '/manifest.json'
        try:
            return bool(self.store.get_bytes(key))
        except Exception as exc:          # noqa: BLE001 -- only "absent" is an answer
            if isinstance(exc, (KeyError, FileNotFoundError)) or _absent(exc):
                return False
            raise

    def _ask(self) -> None:
        if self.halted is None and self.stop is not None:
            try:
                self.stop()
            except BaseException as exc:          # noqa: BLE001 -- raised here and again by raise_if_stopped
                self.halted = exc
        self.raise_if_stopped()

    def raise_if_stopped(self) -> None:
        if self.halted is not None:
            raise self.halted

    def begin(self, idempotency_key: str, *, provider: str):
        self._ask()
        return super().begin(idempotency_key, provider=provider)

    def begin_priced(self, idempotency_key: str, *, provider: str, usd):
        self._ask()
        return super().begin_priced(idempotency_key, provider=provider, usd=usd)


# ---- step 2: build --------------------------------------------------------------------------------------------------------------------------------------
ALSO = ('The customer asked for these other changes in the same message as an addition, in his own words. Make exactly them to current_code and nothing else; keep the pictures, the '
        'way added stages are read (Packs), every g.save and g.load key and everything he did not name. His words: ')


class Checked:
    """The verification chain, and then one more check of this addition: a problem of it is a finding the repair round gets."""
    def __init__(self, inner, check):
        self.inner, self.check = inner, check

    def __getattr__(self, name):
        return getattr(self.inner, name)

    def execute(self, *, repository: dict, spec) -> ExecutionReport:
        report = self.inner.execute(repository=repository, spec=spec)
        if not report.passed:
            return report
        problems = self.check(repository)
        return report if not problems else _failed(report, problems)


def _failed(report: ExecutionReport, problems: list) -> ExecutionReport:
    failures = tuple(AcceptanceFailure(B.GAME_PROBE_FAILURE_ID, str(p)[:900], '') for p in problems)
    return ExecutionReport(False, (*report.failures, *failures), report.build_log, 1)


def reads_packs(engine, base: dict):
    """The check of any change of a game that holds added stages, or None for every other game: the changed code still reads them and they still play. Without it a
    rewritten game.js that forgot them passed every check, and the game ended at the last stage of its own code."""
    if not (PK.read(base) or {}).get('packs'):
        return None

    def check(files: dict) -> list:
        if 'Packs.get' not in files.get(B.CODE_FILE, ''):
            return ['the game no longer reads its added stages: current_code reads them with Packs.count(), Packs.get(i) and Packs.start(); keep every one of those lines']
        return PP.problems_of(stages_check(played(files), engine.sandbox, trace=False, stages=PP.sample_of(PK.total(files) - PK.read(files)['builtin'])))
    return check


def _recorded(engine, repository: dict, state) -> dict:
    """The run of the game as it is BEFORE the conversion, on the page the kit of today builds from its own code, taken before anything is bought: what the
    converted game is compared with. A game that cannot be run that way is not converted."""
    from . import edit as E
    state.code = repository[B.CODE_FILE]
    try:
        got = stages_check(played({**repository, **E._files(state, repository)}), engine.sandbox, trace=True, stages=[]).get('trace')
    except Exception as exc:          # noqa: BLE001 -- said to him, with nothing bought
        from ..verification_verdict import reraise_control
        reraise_control(exc)
        logging.getLogger(__name__).warning('GAME_ADDITION_NOT_RECORDED: %s: %s', type(exc).__name__, str(exc)[:300])
        got = None
    if not got or not got.get('rows'):
        raise Refused(_say(state.lang, 'לא הצלחנו להריץ את המשחק הקיים כדי להשוות אליו, ולכן לא משנים אותו. לא נקנה דבר.',
                           'The game as it is could not be run to compare against, so it is not changed. Nothing was bought.',
                           'تعذر تشغيل اللعبة الحالية للمقارنة بها، لذلك لن نغيّرها. لم يتم شراء أي شيء.'))
    return got


def build(engine, *, spec, repository: dict, digest: str, state, target_markets: tuple, rights_evidence: tuple) -> CandidateOutcome:
    """Step 2: the customer approved the plan with this digest. Every ending says what was bought: a candidate in its lines, anything raised in
    `addition_ending`, which the worker writes on the change (with the digest that "try again with the same plan" uses, once the plan was taken up)."""
    held: dict = {}
    try:
        return _build(engine, spec=spec, repository=repository, digest=digest, state=state, target_markets=target_markets, rights_evidence=rights_evidence, held=held)
    except BaseException as exc:
        again = 'journal' in held
        got = receipt(held.get('journal'), held.get('build_id'), held.get('before', 0), state.lang, missing=getattr(exc, 'missing', ()), again=again)
        exc.addition_ending = {'receipt': got, 'lines': [got['text']], **({'again': digest} if again else {})}
        raise


def _build(engine, *, spec, repository: dict, digest: str, state, target_markets: tuple, rights_evidence: tuple, held: dict) -> CandidateOutcome:
    """Buy the new art, write the stages (and, once, the code that reads them), verify."""
    from . import edit as E
    lang = state.lang
    plan, control = _approved(repository, digest, lang)['plan'], engine.control
    build_id = addition_id(repository, plan)
    _not_turned_down(engine, build_id, lang)
    words = _his_words(engine, plan, lang)
    _may_be_made(engine, words, plan, lang, target_markets=target_markets, rights_evidence=rights_evidence)          # the last place before money
    if control is not None:
        control.checkpoint()
    from ..game_video import MAX_BUILD_USD
    limit = min(MAX_BUILD_USD, Decimal(plan['spent_before']) + Decimal(plan['limit_usd']))          # the accepted total on top of what was bought before it, under the cap of one addition
    got = engine.art_plan(build_id, limit_usd=max(limit, Decimal('0.000001')), stop=None if control is None else control.checkpoint,
                          asker=engine.modification_id) if engine.art_plan is not None else None
    state.art_plan, journal = got if got is not None else (None, None)
    if state.art_plan is not None and engine.watch_pictures is not None:
        engine.watch_pictures(state)
    if state.art_plan is None:
        raise Refused(_say(lang, 'אין כרגע ספק תמונות, ולכן אי אפשר להוסיף. לא נקנה דבר.', 'No picture provider is available, so nothing can be added. Nothing was bought.',
                           'لا يوجد مزود صور حالياً، لذلك لا يمكن الإضافة. لم يتم شراء أي شيء.'))
    held.update(journal=journal, build_id=build_id, before=plan['spent_before'])
    state.build_id = state.picture_build_id = build_id
    state.request = f"{spec.summary}\n\nAN ADDITION TO THIS GAME: {plan['summary']}"
    B.restore_state(state, repository)
    if state.art is None and (plan['backgrounds'] or plan['roles'] or plan['motions']):
        raise Refused(_say(lang, 'המשחק הזה נבנה בלי תמונות שנוצרו. לא נקנה דבר.', 'This game was made without generated pictures. Nothing was bought.', 'صُنعت هذه اللعبة بدون صور مولَّدة. لم يتم شراء أي شيء.'))
    converts = plan['new_stages'] and PK.read(repository) is None          # the one change of the code that lets it read stages as data
    before = _recorded(engine, repository, state) if converts else None          # before anything is bought
    if plan['backgrounds'] or plan['roles'] or plan['motions']:
        after, lines = buy(state, plan, repository, build_id=build_id, control=control, journal=journal)
    else:
        after, lines = dict(repository), []          # only stages: nothing is bought
    after[FILE] = _written(plan, 'built')
    state.request = f"{spec.summary}\n\nAN ADDITION TO THIS GAME, IN THE CUSTOMER'S WORDS: {words}"          # after the pictures: they are asked with the plan's own line
    asked = f"{words}\n\nOF THIS, MAKE NOW ONLY: {plan['summary']}"
    made, why, why_not, result, executor = 0, None, None, None, None
    if converts:
        after[PK.INDEX] = PK.index_text(PK.new_index(0, '', {}))
        listener = Listening(engine.gateway)
        result, executor = engine.road(spec, after, asked, state, instead=CONVERT + json.dumps(plan, ensure_ascii=False), gateway=listener,
                                       check=lambda files: PP.differences(before, stages_check(played(files), engine.sandbox, trace=True, stages=[], save=before.get('save'))['trace']))
        candidate, report = dict(result.repository), result.report
        builtin, fmt, example = (listener.last.get(k) for k in ('builtin_stages', 'stage_format', 'stage_example'))
        if report.passed:
            if not before.get('won'):
                lines.append(_say(lang, 'לא נבדק שאפשר לנצח: ריצת הבדיקה לא הגיעה לסוף השלב האחרון של המשחק כמו שהיה. כדאי לשחק עד הסוף.',
                                  'Winning was not checked: the test run did not reach the end of the last stage of the game as it was. Play it to the end.',
                                  'لم يُفحص إمكان الفوز: لم تصل جولة الفحص إلى نهاية المرحلة الأخيرة في اللعبة كما كانت. العبوها حتى النهاية.'))
            if not before.get('save'):
                lines.append(_say(lang, 'לא נבדקה שמירה קודמת: המשחק לא שמר כלום בריצת הבדיקה.', 'An earlier save was not checked: the game saved nothing in the test run.',
                                  'لم يُفحص حفظ سابق: لم تحفظ اللعبة شيئاً في جولة الفحص.'))
            if isinstance(builtin, bool) or not isinstance(builtin, int) or not 0 < builtin <= PK.MAX_STAGES or not isinstance(fmt, str) or not fmt.strip() or not isinstance(example, dict) or 'Packs.get' not in candidate[B.CODE_FILE]:
                report = _failed(report, ['the game was not changed to read added stages (builtin_stages, stage_format, stage_example and Packs.get)'])
            else:
                candidate[PK.INDEX] = PK.index_text(PK.new_index(builtin, fmt[:PK.STAGE_CHARS], example))
    elif plan['new_stages'] or plan['stage_edits']:
        candidate, report = after, None          # the engine reads packs already: not a line of the code changes
    else:
        result, executor = engine.road(spec, after, asked, state, instead=ADD + json.dumps(plan, ensure_ascii=False), check=reads_packs(engine, after))
        candidate, report = dict(result.repository), result.report
    if plan.get('also') and (report is None or report.passed):          # the rest of his message, with the whole message as its context
        result, executor = engine.road(spec, candidate, ' | '.join(plan['also']), state,
                                       instead=ALSO + json.dumps({'make_these': plan['also'], 'his_whole_message': plan['message']}, ensure_ascii=False), check=reads_packs(engine, candidate))
        candidate, report = dict(result.repository), result.report
    changed = []
    if plan['stage_edits'] and (report is None or report.passed):          # only the packs of those stages are written again
        candidate, changed, why_not = rewrite_packs(TaskTaggedGateway(engine.gateway, 'modification'), candidate, plan, state, control=control)
    if plan['new_stages'] and (report is None or report.passed):
        index = PK.read(candidate)
        if index['builtin'] + sum(p['count'] for p in index['packs']) + plan['new_stages'] > PK.MAX_STAGES:
            raise Refused(_say(lang, f"משחק מחזיק עד {PK.MAX_STAGES} שלבים, ובקוד שלו כבר {index['builtin']}. המשחק כמו שהיה.",
                               f"A game holds up to {PK.MAX_STAGES} stages and its code already has {index['builtin']}. The game is as it was.",
                               f"تتسع اللعبة لما يصل إلى {PK.MAX_STAGES} مرحلة، وفي شيفرتها {index['builtin']} بالفعل. اللعبة كما كانت."))
        candidate, made, why = write_packs(TaskTaggedGateway(engine.gateway, 'modification'), candidate, plan, state, control=control)
    if (made or changed) and (report is None or report.passed):
        if isinstance(executor, Checked):          # the conversion comparison is of the code before the stages were written: with them the game no longer ends where it did
            executor = executor.inner
        state.code, state.rejection = candidate[B.CODE_FILE], []
        candidate = {**candidate, **E._files(state, candidate)}
        if executor is None:
            executor = engine.verifier(state, spec)
        report = executor.execute(repository=candidate, spec=spec)
        if report.passed:
            builtin = PK.read(candidate)['builtin']
            added, edited = PK.total(candidate) - builtin, [n - builtin - 1 for n in changed]
            got = stages_check(played(candidate), engine.sandbox, trace=False, stages=sorted({*PP.sample_of(added, made), *edited}))
            if PP.problems_of(got):
                report = _failed(report, PP.problems_of(got))
            else:
                lines.append(bot_line(engine, candidate, sorted({*range(added - made, added), *edited}), builtin, state.lang, control=control))
    _same_files(repository, candidate)
    gates = engine.gates._evaluate_gates(report=report, spec=spec, repository=candidate, followup=words, target_markets=target_markets, rights_evidence=rights_evidence)
    had, has = (B.art_paths(r).get('motions') or {} for r in (repository, candidate))
    moves = not (plan['roles'] or plan['backgrounds'] or plan.get('also')) and any(m in (has.get(r) or {}) and m not in (had.get(r) or {}) for r, m in plan['motions'])
    # a new motion of a character that is there is played by the kit itself: the same game.js with the new clip on its page is what he asked for
    ready = gates.passed and (candidate[B.CODE_FILE] != repository[B.CODE_FILE] or made > 0 or bool(changed) or moves)
    if plan['stage_edits']:
        missed = [e['stage'] for e in plan['stage_edits'] if e['stage'] not in changed]
        late = why_not == 'time' and missed
        lines.append(_say(lang, f"שלבים ששונו: {changed or 'אין'}." + (f' לא שונו: {missed}.' if missed else '') + (' נגמר הזמן של הפעם הזאת; בקשו אותם שוב.' if late else ''),
                          f"Stages changed: {changed or 'none'}." + (f' Not changed: {missed}.' if missed else '') + (' The time of this run ended; ask for them again.' if late else ''),
                          f"المراحل التي تغيرت: {changed or 'لا شيء'}." + (f' لم تتغير: {missed}.' if missed else '') + (' انتهى وقت هذا التشغيل؛ اطلبوها مرة أخرى.' if late else '')))
    if plan['new_stages'] and made:
        rest = plan['new_stages'] - made
        stopped = {'time': _say(lang, ' נגמר הזמן של הפעם הזאת.', ' The time of this run ended.', ' انتهى وقت هذا التشغيل.'),
                   'model': _say(lang, ' כתיבת ההמשך נכשלה.', ' Writing the rest failed.', ' تعذرت كتابة الباقي.')}.get(why, '')
        lines.append(_say(lang, f"נכתבו {made} מתוך {plan['new_stages']} שלבים; במשחק {PK.total(candidate)} שלבים." + (f'{stopped} בקשו להוסיף עוד {rest} שלבים, והוא ימשיך מכאן.' if rest else ''),
                          f"{made} of {plan['new_stages']} stages were written; the game has {PK.total(candidate)}." + (f'{stopped} Ask to add {rest} more stages; it continues from here.' if rest else ''),
                          f"تمت كتابة {made} من {plan['new_stages']} مرحلة، وفي اللعبة الآن {PK.total(candidate)}." + (f'{stopped} اطلبوا إضافة {rest} مرحلة أخرى وسيستمر من هنا.' if rest else '')))
    again = not ready and gates.blocking_gate != 'rights'          # the same plan would be judged the same way
    got = receipt(journal, build_id, plan['spent_before'], lang, again=again, candidate=ready)
    lines.append(got['text'])
    assessment = ChangeAssessment('change_request', 'an approved addition to a game (game_free/continue_game.py)', (), ready)
    return Outcome('ready_for_review' if ready else 'failed', assessment, repository, spec, candidate, spec, result.repair_rounds if result is not None else 0, report, gates,
                   diff_modification(old_repository=repository, new_repository=candidate, old_spec=spec, new_spec=spec), ready, 'game_edit').with_lines(lines=lines, made=made, receipt=got, journal=build_id, **({'again': digest} if again else {}))
