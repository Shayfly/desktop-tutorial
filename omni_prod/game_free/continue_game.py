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
Money: the journal of an addition is named by the game it continues (the sha256 of its game.js), so a restart, a second attempt or a refused candidate asks
and pays nothing again; pictures and video are held in it before each request (game_video.BuildBudgetJournal: 20 USD; the video provider's own limit 10 USD).
Everything the version already holds stays byte for byte (_same_files). Nothing is drawn by code.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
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
from ..providers.image_provider import BuildBudgetJournal
from . import builder as B
from . import packs as PK
from . import packs_probe as PP

FILE = '.omni/addition.json'
SCHEMA = '148ai.game-addition/1'
MARK = re.compile(r'\[\[148ai-game-add:([0-9a-f]{64})\]\]')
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
        if self.asks and isinstance(got, dict) and isinstance(got.get('addition'), dict) and not got.get('code'):
            raise Asked(got['addition'])
        if isinstance(got, dict) and got.get('code'):
            self.last = {**self.last, **got}
        return got


def _lines_of(value, lang: str) -> list:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
        raise Refused(_say(lang, 'לא הצלחנו לקבוע מה להוסיף. נסחו שוב את הבקשה.', 'We could not settle what to add. Word the request again.', 'لم نتمكن من تحديد ما يجب إضافته.'))
    return value


class Plain(Exception):
    """The model called it an addition but names nothing new, only other changes: it is a change of the game, on the road of before."""


def _quotes(answer: dict, followup: str, lang: str) -> list[str]:
    """Every part of the answer quotes his message word for word (spaces aside), or nothing is offered and he is asked once. Code reads no meaning
    from the words: it only checks that the model's quotes are his. Returns the other things he asked for."""
    said = ' '.join(own_words(followup).split())
    other = answer.get('other_changes') or []
    items = [x for key in ('backgrounds', 'roles', 'motions', 'stage_changes') for x in _lines_of(answer.get(key), lang)]
    quotes = [x.get('quote') for x in items] + ([answer.get('stages_quote')] if answer.get('new_stages') else []) + (other if isinstance(other, list) else [other])
    if not all(isinstance(q, str) and q.split() and ' '.join(q.split()) in said for q in quotes):
        raise Question(_say(lang, 'לא הייתי בטוח מה להוסיף. מה בדיוק להוסיף, וכמה? לא נקנה דבר.', 'I was not sure what to add. What exactly should be added, and how many? Nothing was bought.',
                           'لم أكن متأكداً مما يجب إضافته. ماذا بالضبط، وكم؟ لم يتم شراء أي شيء.'))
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
    """The validated plan: what is new, and the motions that will be asked. Refused when it names something that exists, something unknown, or passes MAX_STAGES."""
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
                           f'تتسع اللعبة لـ {PK.MAX_STAGES} مرحلة. فيها {now}.'))
    backgrounds = []
    for x in _lines_of(answer.get('backgrounds'), lang):
        about, moving = x.get('about'), x.get('moving')
        if not isinstance(about, str) or not about.strip():
            raise Question(_say(lang, 'מה יהיה ברקע החדש?', 'What should the new background show?', 'ماذا تظهر الخلفية الجديدة؟'))
        backgrounds.append({'about': about.strip()[:300], 'moving': moving.strip()[:200] if isinstance(moving, str) and moving.strip() else None})
    raw_roles = _lines_of(answer.get('roles'), lang)
    roles, problems = GA.parse_sprites([{k: x.get(k) for k in ('role', 'kind', 'look')} for x in raw_roles], (), plan=True)
    problems += [f"role {r['role']!r} already exists" for r in roles if r['role'] in have]
    problems += [f"kind {r['kind']!r} cannot be added" for r in roles if r['kind'] not in NEW_KINDS]
    if problems:
        raise Refused(_say(lang, 'לא הצלחנו לקבוע מה להוסיף. נסחו שוב את הבקשה.', 'We could not settle what to add. Word the request again.', 'لم نتمكن من تحديد ما يجب إضافته.') + ' (' + '; '.join(problems)[:300] + ')')
    asked_motions = _lines_of(answer.get('motions'), lang)
    report = json.loads(repository[B.NOTES_FILE]).get('generated_art') or {}
    motions, characters = [], {}
    if 'video' in report:                  # a game made without video gets none added (builder.restore_state)
        video = report['video']
        genre = video.get('genre') or 'action'
        characters = MV.parse_characters(raw_roles)
        rep = {'video': {'motion_set': video.get('motion_set')} if video.get('motion_set') else {}, 'characters': {**(report.get('characters') or {}), **characters}}
        motions = [[r['role'], m] for r in roles for m in MV.wanted(rep, r['role'], r['kind'], genre)]
        made = art.get('motions') or {}
        for x in asked_motions:
            role, motion = x.get('role'), x.get('motion')
            if role not in have or motion not in GM.MOTION_RANK and motion not in MV.EXTRA and motion not in ('run', 'walk', 'idle'):
                raise Refused(_say(lang, f'אי אפשר להוסיף את התנועה {motion!r} לדמות {role!r}.', f'The motion {motion!r} cannot be added to {role!r}.', f'لا يمكن إضافة الحركة {motion!r} إلى {role!r}.'))
            if motion not in (made.get(role) or {}) and [role, motion] not in motions:
                motions.append([role, motion])
    edits = _stage_changes(answer, repository, also, lang)
    plan = {'stage_edits': edits, 'of': hashlib.sha256(repository[B.CODE_FILE].encode('utf-8')).hexdigest(), 'summary': str(answer.get('summary') or '')[:400], 'new_stages': stages,
            'backgrounds': backgrounds, 'roles': roles, 'characters': characters, 'motions': motions, 'also': also,
            'quotes': [q for q in [answer.get('stages_quote') if stages else None, *(x.get('quote') for key in ('backgrounds', 'roles', 'motions', 'stage_changes') for x in answer.get(key) or [])] if q]}
    if not (stages or backgrounds or roles or motions or edits):
        if also:
            raise Plain()
        raise Refused(_say(lang, 'כל מה שביקשתם כבר קיים במשחק.', 'Everything you asked for is already in the game.', 'كل ما طلبتموه موجود بالفعل في اللعبة.'))
    return plan


def digest_of(plan: dict) -> str:
    return hashlib.sha256(json.dumps(plan, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def addition_id(repository: dict) -> str:
    """The build id of the journal, the pictures and the video of an addition to THIS version: the same for every attempt until the version changes. It reads the
    code, the pictures' record and the packs' index, so two additions that leave the code alone are still two journals (each with its own picture cap)."""
    text = '\x00'.join(repository.get(p) or '' for p in (B.CODE_FILE, B.ART_FILE, PK.INDEX))
    return 'gadd-' + hashlib.sha256(text.encode('utf-8')).hexdigest()[:32]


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


def estimate(plan: dict, repository: dict, owner: bool, env) -> dict:
    """{'total', 'video', 'pictures', 'lines'} for this plan; raises Refused when a price is not configured (no estimate, so nothing is offered)."""
    from ..game_video import MAX_BUILD_USD
    p = prices(env)
    lang = json.loads(repository[B.NOTES_FILE]).get('lang') or 'he'
    if (plan['backgrounds'] and p['picture'] is None) or (plan['roles'] and p['sprite'] is None):
        raise Refused(_say(lang, 'אין מחיר מוגדר לתמונה, ולכן אי אפשר לתת הערכה. לא נקנה דבר.', 'No picture price is configured, so no estimate can be given. Nothing was bought.', 'لا يوجد سعر محدد للصورة.'))
    backgrounds, layers = len(plan['backgrounds']), len(GL.LAYERS) * len(plan['backgrounds']) if _has_layers(repository, owner) else 0
    unit = max((x for x in (p['picture'], p['sprite']) if x is not None), default=Decimal('0'))          # what the journal counts for any picture (game_video.budget_journal)
    pictures = (backgrounds + layers + len(plan['roles'])) * unit
    has_video = 'video' in (json.loads(repository[B.NOTES_FILE]).get('generated_art') or {})
    loops = sum(1 for b in plan['backgrounds'] if b['moving']) if has_video else 0
    clips = len(plan['motions'])
    video = clips * p['clip'] + loops * p['loop']
    if p['video_cap'] is not None:
        video = min(video, p['video_cap'])
    total = pictures + video
    if total > MAX_BUILD_USD:
        raise Refused(_say(lang, f'התוספת הזאת גדולה מהתקרה של {MAX_BUILD_USD}$. בקשו פחות בפעם אחת.', f'This addition is over the {MAX_BUILD_USD} USD cap. Ask for less at a time.', f'هذه الإضافة تتجاوز سقف {MAX_BUILD_USD}$.'))
    lines = [_say(lang, f"שלבים: {plan['new_stages']} נכתבים כנתונים, בלי עלות תמונה מעבר למה שלמטה.", f"Stages: {plan['new_stages']}, written as data, no picture price beyond what is below.", f"مراحل: {plan['new_stages']}."),
             _say(lang, f"תמונות (הערכה): ({backgrounds} רקעים + {layers} שכבות עומק + {len(plan['roles'])} דמויות/חפצים) × {unit}$ = {pictures}$",
                  f"Pictures (estimate): ({backgrounds} backgrounds + {layers} depth layers + {len(plan['roles'])} characters/items) x {unit} USD = {pictures} USD",
                  f"الصور (تقدير): {pictures}$"),
             _say(lang, f"וידאו (הערכה): {clips} תנועות × {p['clip']}$ ועוד {loops} רקעים נעים × {p['loop']}$ = {video}$" + (f" (תקרה לתוספת: {p['video_cap']}$; מה שמעבר לה לא ייקנה)" if p['video_cap'] is not None else ''),
                  f"Video (estimate): {clips} motions x {p['clip']} USD and {loops} moving backgrounds x {p['loop']} USD = {video} USD" + (f" (cap of one addition: {p['video_cap']} USD; nothing is bought past it)" if p['video_cap'] is not None else ''),
                  f"الفيديو (تقدير): {video}$"),
             _say(lang, f'סה"כ הערכה: {total}$. הבסיס: המחירים המוגדרים במערכת, לא מדידה; לא כולל את שיחות המודל שכותב את הקוד. זו גם התקרה: על תמונות ווידאו לא יוצא יותר מזה. שום דבר לא נקנה לפני שתאשרו.',
                  f'Total, an estimate (הערכה): {total} USD. Basis: the configured prices, not a measurement; the calls of the code-writing model are not included. It is also the limit: no more than this is spent on pictures and video. Nothing is bought before you approve.',
                  f'المجموع (تقدير): {total}$. وهو أيضاً الحد الأقصى. لا يتم شراء أي شيء قبل موافقتكم.')]
    if plan['motions'] == [] and plan['roles'] and not has_video:
        lines.append(_say(lang, 'המשחק נבנה בלי וידאו, ולכן התוספת תהיה תמונות בלבד.', 'The game was made without video, so the addition is pictures only.', 'صُنعت اللعبة بدون فيديو.'))
    return {'total': total, 'video': video, 'pictures': pictures, 'lines': lines}


# ---- what the version keeps ------------------------------------------------------------------------------------------------------------------------------
def record(repository: dict) -> dict | None:
    if FILE not in repository:
        return None
    got = json.loads(repository[FILE])
    if got.get('schema') != SCHEMA:
        raise ValueError(f'{FILE} is not of schema {SCHEMA}')
    return got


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


def proposal(engine, *, spec, repository: dict, state, answer: dict, followup: str) -> CandidateOutcome:
    """Step 1: the candidate is the same game and the plan. Nothing is bought, nothing is billed."""
    plan = plan_of(answer, repository, state, followup)
    art = B.art_paths(repository)
    if (plan['backgrounds'] or plan['roles']) and not (art['hero'] or art['stages'] or art['sprites']):
        raise Refused(_say(state.lang, 'המשחק הזה נבנה בלי תמונות שנוצרו, ולכן אי אפשר להוסיף לו ציורים באותו סגנון.', 'This game was made without generated pictures, so nothing can be added in its style.', 'صُنعت هذه اللعبة بدون صور مولدة.'))
    need, left, fit = room(repository, plan, state.owner)
    if need > left:
        raise Refused(_say(state.lang, f'המשחק כמעט מלא: יש בו מקום לעוד {fit} רקעים בלבד (ביקשתם {len(plan["backgrounds"])}). לא נקנה דבר, ומה שיש נשאר כמו שהוא.',
                           f'The game is nearly full: there is room for {fit} more backgrounds (you asked for {len(plan["backgrounds"])}). Nothing was bought and the game is as it was.',
                           f'اللعبة شبه ممتلئة: هناك مكان لـ {fit} خلفيات أخرى فقط. لم يتم شراء أي شيء.'))
    guess = estimate(plan, repository, state.owner, os.environ)
    spent = getattr(engine.art_plan, 'spent', None)          # what an earlier attempt of this game already bought: the accepted total comes on top of it, never more
    plan['limit_usd'], plan['spent_before'] = str(guess['total']), str(spent(addition_id(repository)) if spent else 0)
    candidate = {**repository, FILE: _written(plan, 'proposed')}
    lines = [plan['summary'] or _say(state.lang, 'תוספת למשחק', 'An addition to the game', 'إضافة إلى اللعبة'),
             _say(state.lang, f"שלבים חדשים: {plan['new_stages']}. רקעים חדשים: {len(plan['backgrounds'])}. דמויות וחפצים חדשים: {', '.join(r['role'] for r in plan['roles']) or 'אין'}.",
                  f"New stages: {plan['new_stages']}. New backgrounds: {len(plan['backgrounds'])}. New characters and items: {', '.join(r['role'] for r in plan['roles']) or 'none'}.",
                  f"مراحل جديدة: {plan['new_stages']}."),
             *([_say(state.lang, 'מהמילים שלכם: ', 'From your words: ', 'من كلماتكم: ') + ' | '.join(f'"{q}"' for q in dict.fromkeys(plan['quotes']))] if plan['quotes'] else []),
             *([_say(state.lang, 'שלבים שישתנו: ', 'Stages that will change: ', 'المراحل التي ستتغير: ') + ' | '.join(f"{e['stage']}: {e['change']}" for e in plan['stage_edits'])] if plan['stage_edits'] else []),
             *([_say(state.lang, 'ובאותה פעם גם: ', 'And in the same step: ', 'وأيضاً: ') + ' | '.join(f'"{q}"' for q in plan['also'])] if plan['also'] else []),
             _say(state.lang, 'מה שלא מופיע כאן לא ייעשה.', 'What is not listed here will not be done.', 'ما ليس مذكوراً هنا لن يتم.'), *guess['lines'],
             _say(state.lang, 'אישור = להתחיל. השלבים והתמונות הקיימים לא משתנים ולא משולמים שוב.', 'Approve = start. What exists does not change and is not paid again.', 'الموافقة = البدء.')]
    return Outcome('ready_for_review', ChangeAssessment('change_request', 'an addition to a game, proposed and estimated (game_free/continue_game.py): nothing was bought', (), False),
                   repository, spec, candidate, spec, 0, None, None, None, False, 'game_edit').with_lines(proposal=digest_of(plan), lines=lines)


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
    """Exactly the planned motions and the loops of the new backgrounds: every other (role, motion) and stage is marked done, so nothing of before is asked."""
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
    art.video_done |= {('stage', n) for n in range(have_stages)}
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
        reasons = [str(f.get('reason'))[:120] for f in art.report.get('failed', []) if f.get('role') in missing]
        raise Refused(_say(lang, f"התוספת לא הושלמה. נקנו {len(made)} תמונות ({', '.join(made) or 'אין'}) והן שמורות לניסיון הבא. חסרות: {', '.join(missing)} ({'; '.join(reasons)}). המשחק נשאר כמו שהיה.",
                           f"The addition was not completed. {len(made)} pictures were bought ({', '.join(made) or 'none'}) and are kept for the next attempt. Missing: {', '.join(missing)} ({'; '.join(reasons)}). The game is as it was.",
                           f"لم تكتمل الإضافة. الناقص: {', '.join(missing)}. اللعبة كما كانت."))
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
    lines = [_say(lang, f'נקנו {len(made)} תמונות חדשות.', f'{len(made)} new pictures were bought.', f'تم شراء {len(made)} صور جديدة.')]
    lost = [f"{f.get('role')}/{f.get('motion')}" for f in art.report.get('motions_failed', []) if [f.get('role'), f.get('motion')] in plan['motions']]
    lost += [f"stage-{f.get('stage', 0) + 1}/moving" for f in art.report.get('live_failed', []) if isinstance(f.get('stage'), int) and f['stage'] >= have_stages]
    if lost:
        lines.append(_say(lang, f"תנועות וידאו שלא התקבלו (הדמות עומדת במקומן): {', '.join(lost)}.", f"Video motions that did not come (the character stands instead): {', '.join(lost)}.", f"حركات لم تصل: {', '.join(lost)}."))
    return after, lines


# ---- the stages as data ---------------------------------------------------------------------------------------------------------------------------------
def write_packs(gateway, repository: dict, plan: dict, state, *, control=None) -> tuple[dict, int, str | None]:
    """The new stages, PK.PORTION at a time, each portion its own file. (repository, how many were made, why it stopped or None). A portion that cannot be
    made after a correction stops the run and the portions already made are kept; with none made it raises. The owner's stop and the deadline are raised as they are."""
    from ..verification_verdict import reraise_control
    index = PK.read(repository)
    art = B.art_paths(repository)
    backgrounds = len(art['stages'])
    made, why = 0, None
    previous = PK.data_of(repository, index['packs'][-1]['path'])[-2:] if index['packs'] else [index['example']]
    while made < plan['new_stages']:
        count = min(PK.PORTION, plan['new_stages'] - made)
        if control is not None:
            control.checkpoint()
            control.log('info', _say(state.lang, f"כותב את שלבים {made + 1}-{made + count} מתוך {plan['new_stages']}", f"Writing stages {made + 1}-{made + count} of {plan['new_stages']}",
                                     f"نكتب المراحل {made + 1}-{made + count} من {plan['new_stages']}"))
        ask = {'stage_format': index['format'], 'previous': previous, 'count': count, 'first_stage_number': PK.total(repository) + 1, 'total_after': PK.total(repository) + plan['new_stages'] - made,
               'backgrounds': backgrounds, 'new_backgrounds': list(range(backgrounds - len(plan['backgrounds']), backgrounds)), 'roles': sorted(art['sprites']),
               'request': plan['summary'], 'title': state.title, 'lang': state.lang}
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
            why = f'{type(exc).__name__}: {str(exc)[:200]}'
            if not made:
                raise Refused(_say(state.lang, f'לא הצלחנו לכתוב את השלבים החדשים ({why}). התמונות שנקנו שמורות לניסיון הבא, והמשחק כמו שהיה.',
                                   f'The new stages could not be written ({why}). The pictures bought are kept for the next attempt and the game is as it was.',
                                   f'تعذر كتابة المراحل الجديدة ({why}).')) from exc
            break
        repository, index = PK.add(repository, index, stages)
        previous, made = stages[-2:], made + count
        if control is not None:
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
    packs, changed, why, seen = {}, [], None, 0
    for edit in plan['stage_edits']:
        packs.setdefault(PK.at(index, edit['stage'])[0], []).append(edit)
    for pack, edits in sorted(packs.items()):
        data = PK.data_of(repository, index['packs'][pack]['path'])
        if control is not None:
            control.checkpoint()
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
            why = f'{type(exc).__name__}: {str(exc)[:200]}'
            continue
        for e, new in zip(edits, stages):
            data[PK.at(index, e['stage'])[1]] = new
            changed.append(e['stage'])
        repository = PK.replace(repository, index, pack, data)
    if not changed and not plan['new_stages']:
        raise Refused(_say(state.lang, f'לא הצלחנו לשנות את השלבים ({why}). המשחק כמו שהיה.', f'The stages could not be changed ({why}). The game is as it was.', f'تعذر تغيير المراحل ({why}).'))
    return repository, sorted(changed), why


def bot_line(engine, repository: dict, ks: list, builtin: int, lang: str, *, control=None) -> str:
    """Whether the simple bot finished each new or changed stage. Information only: it never fails a game, and what it cannot decide is said."""
    from .probe import _bot
    if control is not None:
        control.log('info', _say(lang, f'בודק עם שחקן אוטומטי {len(ks)} שלבים', f'The test bot is checking {len(ks)} stages', f'نفحص {len(ks)} مراحل آلياً'))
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
    parts = [_say(lang, f'שחקן אוטומטי פשוט סיים את השלבים: {done or "אף אחד"}.', f'The simple test bot finished stages: {done or "none"}.', f'أنهى اللاعب الآلي المراحل: {done or "لا شيء"}.')]
    if open_:
        parts.append(_say(lang, f'לא הוכרע (הוא לא מכיר את המשחק, זה לא אומר שאי אפשר לסיים; כדאי לשחק בהם): {open_}.',
                          f'Not decided (it does not know the game; this does not mean they cannot be finished; play them): {open_}.', f'لم يُحسم: {open_}.'))
    if skipped:
        parts.append(_say(lang, f'לא נבדקו: {skipped}.', f'Not checked: {skipped}.', f'لم تُفحص: {skipped}.'))
    return ' '.join(parts)


def stages_check(files: dict, sandbox, *, trace: bool, stages: list, bot: list = (), script: list = ()) -> dict:
    """packs_probe.play in the sandbox, or here when the engine has none (tests)."""
    if sandbox is None:
        return PP.play_files({p: file_bytes(p, c) for p, c in files.items()}, trace=trace, stages=stages, bot=bot, script=script)
    from pathlib import Path
    from ..browser_probe import BROWSER_PROFILE, describe_exit, probe_tail
    from ..sandbox_script import staged_script
    files = {**files, 'omni_bot.json': json.dumps(list(script))} if bot else files
    staged, argv = staged_script(files, 'free_game_stages', Path(PP.__file__).read_text(encoding='utf-8'), 'bot' if bot else 'trace' if trace else 'stages', *map(str, bot or stages))
    result = sandbox._run(staged, argv, 'free-game-stages', profile=BROWSER_PROFILE)
    lines = [x for x in str(result.get('stdout', '')).splitlines() if x.startswith(PP.PREFIX)]
    if not lines or int(result.get('returncode', 0) or 0):
        raise RuntimeError(f"NOT_RUN: the stages check returned no result ({describe_exit(result.get('returncode'))}); {probe_tail(result, 400)}")
    return json.loads(lines[-1][len(PP.PREFIX):])


def played(repository: dict) -> dict:
    """The files a browser needs: the page, the pictures and the packs."""
    return {p: c for p, c in repository.items() if p == B.PAGE_FILE or p.startswith(('assets/', 'packs/'))}


def art_plans(gateway, *, account_id, rows, store, env=None, urlopen=None):
    """build id -> the builder.ArtPlan of an addition (None when generated art is off for this account): the build's own wiring (worker_tasks.game_engine_for),
    with the journal named by the addition. `rows()` gives the durable submission journal."""
    def journal_of(build_id: str, limit_usd, stop):
        from .. import game_video as GV
        values = os.environ if env is None else env
        journal = GV.budget_journal(rows(), build_id=build_id, env=values, picture_cap=GA.MAX_IMAGES, cap_usd=limit_usd, kind=AdditionJournal)
        journal.stop = stop
        return journal

    def make(build_id: str, *, limit_usd, stop=None):
        from .. import game_video as GV
        from ..game_look_choice import GAME_TRANSLATION_TOKENS
        from ..game_motion_library import Characters
        from ..image_prompt import gateway_translator
        from ..providers.image_provider import build_image_provider
        values = os.environ if env is None else env
        if not GA.art_enabled(account_id):
            return None
        journal = journal_of(build_id, limit_usd, stop)
        with_video = GV.video_enabled(account_id)
        provider = build_image_provider(values, journal=journal, artifact_store=store, **({'urlopen': urlopen} if urlopen else {}))
        if provider is None:
            return None
        plan = GA.ArtPlan(provider=provider, translate=gateway_translator(gateway, max_tokens=GAME_TRANSLATION_TOKENS, policy_goes_up=True),
                          video=GV.open_studio(build_id, env=values, journal=journal, artifact_store=store, account_id=account_id) if with_video else None,
                          characters=Characters(store, account_id=account_id) if with_video and store is not None and account_id else None)
        return plan, journal

    make.spent = lambda build_id: journal_of(build_id, 1, None).spent_usd()
    return make


class AdditionJournal(BuildBudgetJournal):
    """The journal of one addition: every request that costs (a picture, a clip, a background loop) is begun here, so here the owner's stop and the time budget
    are asked BEFORE each purchase, and the money cap is the total he accepted. What was raised is kept and raised again on the build's own thread."""
    stop = None
    halted = None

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


def build(engine, *, spec, repository: dict, digest: str, state, target_markets: tuple, rights_evidence: tuple) -> CandidateOutcome:
    """Step 2: the customer approved the plan with this digest. Buy the new art, write the stages (and, once, the code that reads them), verify."""
    from . import edit as E
    lang, rec = state.lang, record(repository)
    if (rec is None or rec['digest'] != digest or rec['status'] != 'proposed'
            or rec['plan']['of'] != hashlib.sha256(repository[B.CODE_FILE].encode('utf-8')).hexdigest()):
        raise Refused(_say(lang, 'ההצעה הזאת כבר לא תקפה (המשחק השתנה או שהתוספת כבר נבנתה). בקשו שוב את התוספת. לא נקנה דבר.',
                           'This proposal no longer holds (the game changed, or the addition was built). Ask for the addition again. Nothing was bought.', 'هذا الاقتراح لم يعد صالحاً.'))
    plan, build_id, control = rec['plan'], addition_id(repository), engine.control
    if control is not None:
        control.checkpoint()
    limit = Decimal(plan['spent_before']) + Decimal(plan['limit_usd'])          # the accepted total on top of what was bought before it: the same for every attempt
    got = engine.art_plan(build_id, limit_usd=max(limit, Decimal('0.000001')), stop=None if control is None else control.checkpoint) if engine.art_plan is not None else None
    state.art_plan, journal = got if got is not None else (None, None)
    if state.art_plan is None:
        raise Refused(_say(lang, 'אין כרגע ספק תמונות, ולכן אי אפשר להוסיף. לא נקנה דבר.', 'No picture provider is available, so nothing can be added. Nothing was bought.', 'لا يوجد مزود صور حالياً.'))
    state.build_id = state.picture_build_id = build_id
    state.request = f"{spec.summary}\n\nAN ADDITION TO THIS GAME: {plan['summary']}"
    B.restore_state(state, repository)
    if state.art is None and (plan['backgrounds'] or plan['roles'] or plan['motions']):
        raise Refused(_say(lang, 'המשחק הזה נבנה בלי תמונות שנוצרו. לא נקנה דבר.', 'This game was made without generated pictures. Nothing was bought.', 'صُنعت هذه اللعبة بدون صور.'))
    if plan['backgrounds'] or plan['roles'] or plan['motions']:
        after, lines = buy(state, plan, repository, build_id=build_id, control=control, journal=journal)
    else:
        after, lines = dict(repository), []          # only stages: nothing is bought
    after[FILE] = _written(plan, 'built')
    made, why, why_not, result, executor = 0, None, None, None, None
    if plan['new_stages'] and PK.read(repository) is None:          # the one change of the code that lets it read stages as data
        after[PK.INDEX] = PK.index_text(PK.new_index(0, '', {}))
        before = stages_check(played(repository), engine.sandbox, trace=True, stages=[])['trace']
        listener = Listening(engine.gateway)
        result, executor = engine.road(spec, after, plan['summary'], state, instead=CONVERT + json.dumps(plan, ensure_ascii=False), gateway=listener,
                                       check=lambda files: PP.differences(before, stages_check(played(files), engine.sandbox, trace=True, stages=[])['trace']))
        candidate, report = dict(result.repository), result.report
        builtin, fmt, example = (listener.last.get(k) for k in ('builtin_stages', 'stage_format', 'stage_example'))
        if report.passed:
            if isinstance(builtin, bool) or not isinstance(builtin, int) or not 0 < builtin <= PK.MAX_STAGES or not isinstance(fmt, str) or not fmt.strip() or not isinstance(example, dict) or 'Packs.get' not in candidate[B.CODE_FILE]:
                report = _failed(report, ['the game was not changed to read added stages (builtin_stages, stage_format, stage_example and Packs.get)'])
            else:
                candidate[PK.INDEX] = PK.index_text(PK.new_index(builtin, fmt[:PK.STAGE_CHARS], example))
    elif plan['new_stages'] or plan['stage_edits']:
        candidate, report = after, None          # the engine reads packs already: not a line of the code changes
    else:
        result, executor = engine.road(spec, after, plan['summary'], state, instead=ADD + json.dumps(plan, ensure_ascii=False))
        candidate, report = dict(result.repository), result.report
    if plan.get('also') and (report is None or report.passed):          # the rest of his message
        result, executor = engine.road(spec, candidate, ' | '.join(plan['also']), state, instead=ALSO + json.dumps(plan['also'], ensure_ascii=False))
        candidate, report = dict(result.repository), result.report
    changed = []
    if plan['stage_edits'] and (report is None or report.passed):          # only the packs of those stages are written again
        candidate, changed, why_not = rewrite_packs(TaskTaggedGateway(engine.gateway, 'modification'), candidate, plan, state, control=control)
    if plan['new_stages'] and (report is None or report.passed):
        index = PK.read(candidate)
        if index['builtin'] + sum(p['count'] for p in index['packs']) + plan['new_stages'] > PK.MAX_STAGES:
            raise Refused(_say(lang, f"משחק מחזיק עד {PK.MAX_STAGES} שלבים, ובקוד שלו כבר {index['builtin']}.", f"A game holds up to {PK.MAX_STAGES} stages.", f'تتسع اللعبة لـ {PK.MAX_STAGES} مرحلة.'))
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
    gates = engine.gates._evaluate_gates(report=report, spec=spec, repository=candidate, followup=plan['summary'] or 'addition', target_markets=target_markets, rights_evidence=rights_evidence)
    ready = gates.passed and (candidate[B.CODE_FILE] != repository[B.CODE_FILE] or made > 0 or bool(changed))
    if plan['stage_edits']:
        missed = [e['stage'] for e in plan['stage_edits'] if e['stage'] not in changed]
        lines.append(_say(lang, f"שלבים ששונו: {changed or 'אין'}." + (f' לא שונו: {missed} ({why_not}).' if missed else ''),
                          f"Stages changed: {changed or 'none'}." + (f' Not changed: {missed} ({why_not}).' if missed else ''), f"المراحل التي تغيرت: {changed or 'لا شيء'}."))
    if plan['new_stages'] and made:
        lines.append(_say(lang, f"נכתבו {made} מתוך {plan['new_stages']} שלבים; במשחק {PK.total(candidate)} שלבים." + (f' נעצר כי: {why}' if why else ''),
                          f"{made} of {plan['new_stages']} stages were written; the game has {PK.total(candidate)}." + (f' It stopped because: {why}' if why else ''),
                          f"تمت كتابة {made} من {plan['new_stages']}."))
    assessment = ChangeAssessment('change_request', 'an approved addition to a game (game_free/continue_game.py)', (), ready)
    return Outcome('ready_for_review' if ready else 'failed', assessment, repository, spec, candidate, spec, result.repair_rounds if result is not None else 0, report, gates,
                   diff_modification(old_repository=repository, new_repository=candidate, old_spec=spec, new_spec=spec), ready, 'game_edit').with_lines(lines=lines, made=made)
