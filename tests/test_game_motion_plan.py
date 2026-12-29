"""The motion plan of a game with video (omni_prod/game_motion_plan.py): a build buys only the motions and the backgrounds the approved request asks for or the game really plays. The real builder,
the real picture step and the real video step with its Venice provider and journal; only the two HTTP boundaries and the cutting of a clip are faked, and the code writer's answer is scripted.
No live call, no spend. What this cannot prove: that the live code writer lists the motions and quotes the request as it is asked to. Mutations: tests/negative_controls/game_motion_plan.json."""
from __future__ import annotations

import io
import logging
import re
from pathlib import Path

import pytest
from PIL import Image

from omni_prod import game_motion as GM
from omni_prod import game_motion_plan as MP
from omni_prod import game_moves as MV
from omni_prod import game_studio_art as GA
from omni_prod.game_free import builder as B
from omni_prod.memory_adapters import MemoryArtifactStore
from tests.test_game_actor import node
from tests.test_game_free_sprites import Transport, provider
from tests.test_game_motion import use
from tests.test_game_moves import _quick as _cut
from tests.test_venice_video import Venice, desk

ROOT = Path(__file__).resolve().parents[1]


def _strip() -> bytes:
    out = io.BytesIO()
    Image.new('RGBA', (80, 20), (200, 40, 40, 255)).save(out, format='WEBP')
    return out.getvalue()


def _quick(data, **kw):
    """The cutting of a clip, faked: the fixture's video is no figure on green. A real little strip, so that the build can carry it."""
    out = _cut(data, **kw)
    out.strip = _strip()
    return out
MAX_BRIEF = (ROOT / 'tests' / 'fixtures' / 'last_light_game_brief_owner_2026-12-28.txt').read_text(encoding='utf-8')
HERO_QUOTE = 'לגיבור עמידה, הליכה, ריצה, אגרוף, בעיטה, קפיצה, מכה מיוחדת, פגיעה, נפילה וניצחון'
FOES_QUOTE = 'לאויבים ולבוס עמידה, הליכה, ריצה, מכה, פגיעה ונפילה'
BOSS_QUOTE = 'ושתי מכות משלה'
HERO_ASKED = ('idle', 'walk', 'run', 'punch', 'kick', 'jump', 'special', 'hit', 'fall', 'win')
FOE_ASKED = ('idle', 'walk', 'run', 'punch', 'hit', 'fall')
FOE_SET = {'idle', 'walk', 'run', 'strike-a', 'hit', 'fall'}
BOSS_MOVES = [{'name': 'lunge', 'what': 'lunges far forward with a long low thrust'}, {'name': 'whirl', 'what': 'spins round with both arms out'}]


def code(*, buttons=("s.p.act('punch')", "s.p.act('kick')", 's.p.jump()', "s.p.act('special')"), words='', hero='liam', lang='he'):
    presses = ' '.join(f"if (input.pressed('action{n or ''}')) {call};" for n, call in zip(('', 2, 3, 4), buttons))
    return ("Studio.game({ title: 't', lang: '" + lang + "', texts: { start: 'Tap to play it now', win: 'w', lose: 'l' }, "
            "init: function (g) { var s = g.state; s.p = Studio.actor(g, '" + hero + "', { x: 100, y: 300, tall: 150 }); s.gang = Studio.foes(g, { turns: 1" + words + " }); }, "
            "update: function (g, dt, input) { var s = g.state; " + presses + " }, draw: function (g, c) {} });")


def who(role, kind, asked=(), quote='', moves=(), **more):
    return {'role': role, 'kind': kind, 'look': f'the {role} of this game', 'human': True, **({'moves': list(moves)} if moves else {}),
            'asked': [{'motion': m, 'quote': quote} for m in asked], **more}


MAX_ANSWER = {
    'title': 'אור אחרון', 'lang': 'he', 'design_notes': 'n', 'code': code(),
    'stage_count': {'number': 3, 'quote': '3. גג מגדל בסערה'},
    'sprites': [who('liam', 'hero', HERO_ASKED, HERO_QUOTE, name='ליאם'), who('street-fighter', 'enemy', FOE_ASKED, FOES_QUOTE, name='לוחם רחוב'), who('guard', 'enemy', FOE_ASKED, FOES_QUOTE, name='שומר'),
                {**who('vered', 'boss', FOE_ASKED, FOES_QUOTE, moves=BOSS_MOVES, name='ורד'), 'asked': [{'motion': m, 'quote': FOES_QUOTE} for m in FOE_ASKED] + [{'motion': 'lunge', 'quote': BOSS_QUOTE}, {'motion': 'whirl', 'quote': BOSS_QUOTE}]}],
}


class Writer:
    def __init__(self, answer, on_note):
        self.answer, self.calls, self.on_note = answer, [], on_note

    def complete_json(self, **kw):
        self.calls.append(kw)
        return self.answer


class Built:
    """One whole first round of a build of the owner, on the real path."""

    def __init__(self, request, answer, monkeypatch):
        monkeypatch.setattr(GM, '_ffmpeg_version', lambda exe: 'test')
        monkeypatch.setattr(GM, '_ffmpeg', lambda: 'ffmpeg')
        monkeypatch.setattr(GM, 'make_motion', _quick)
        self.venice, self.pictures, self.clips, self.notes, self.at_first_note = Venice(), Transport(), [], [], None
        real = GM.make_clip

        def make_clip(studio, *, role, **kw):
            out = real(studio, role=role, **kw)
            self.clips.append(role)
            return out

        use(monkeypatch, make_clip)
        draw = GM.draw_videos          # one clip at a time, so that the order the clips were asked in is the order they are listed in
        monkeypatch.setattr(GM, 'draw_videos', lambda *a, **kw: draw(*a, **{**kw, 'parallel': 1}))

        def note(kind, line):
            if self.at_first_note is None:
                self.at_first_note = (len(self.venice.queued()), len(self.pictures.calls))
            self.notes.append(line)

        studio = desk(self.venice, store=MemoryArtifactStore())
        self.state = B.FreeState(build_id='b1', art_plan=GA.ArtPlan(provider(self.pictures), lambda s: 'an action game about one hero who fights his way through the city', video=studio), owner=True)
        self.state.request = request
        self.writer = Writer(answer, note)
        B.FreeGenerator(self.writer, self.state).generate(None)
        self.report = self.state.art.report

    def motions(self, role) -> set:
        return {c.removeprefix(role + '-') for c in self.clips if c.startswith(role + '-')}

    def count(self) -> int:
        return len(self.venice.queued())

    def stage_prompts(self) -> list:
        return [p for p in self.pictures.prompts() if re.search(r'background for stage|stage \d+ of', p, re.I)]


@pytest.fixture
def build(monkeypatch):
    return lambda request, answer: Built(request, answer, monkeypatch)


# ---- the owner's own brief ----------------------------------------------------------------------------------------------------------------------------------
def test_the_owners_brief_buys_the_thirty_motions_it_asks_for_and_three_backgrounds(build):
    b = build(MAX_BRIEF, MAX_ANSWER)
    assert b.motions('liam') == {'idle', 'walk', 'run', 'strike-a', 'strike-b', 'jump', 'special', 'hit', 'fall', 'win'}
    assert b.motions('street-fighter') == b.motions('guard') == FOE_SET
    assert b.motions('vered') == FOE_SET | {'move-lunge', 'move-whirl'}
    assert b.count() == len(b.clips) == 30          # 4.50 USD at 0.15 a clip
    assert len(b.state.art.stages) == 3
    finale = [p for p in b.pictures.prompts() if GA.STAGE_MOODS[-1] in p]
    assert len(finale) == 1 and len([p for p in b.pictures.prompts() if any(m in p for m in GA.STAGE_MOODS)]) == 3
    after = min(b.clips.index(c) for c in ('street-fighter-idle', 'guard-strike-a', 'vered-idle', 'vered-hit'))          # the boss's asked moves come with everybody's walk, not last
    assert b.clips.index('vered-move-lunge') < after and b.clips.index('vered-move-whirl') < after
    told = b.writer.calls[0]['user']
    assert 'WHICH VIDEOS ARE MADE' in told and '"stages": 5' in told


def test_the_list_is_said_before_any_clip_or_background_is_bought_and_the_report_says_what_came(build):
    b = build(MAX_BRIEF, MAX_ANSWER)
    assert b.at_first_note == (0, 0)          # no clip and no picture yet (the hero of this game is a sprite, drawn after)
    head = b.notes[0]
    assert '30 סרטוני דמויות' in head and '4.50' in head and '3 רקעים' in head
    assert b.notes[1].startswith('ליאם: עמידה, הליכה, ריצה, מכה 1, מכה 2, קפיצה') and b.notes[1].endswith('(10)')
    assert b.notes[4] == 'ורד: עמידה, הליכה, ריצה, מכה 1, ספיגת פגיעה, נפילה, lunge, whirl (8)'
    rows = {r['role']: r for r in b.report['motion_report']}
    assert [(len(rows[r]['asked']), len(rows[r]['bought']), len(rows[r]['arrived']), rows[r]['failed']) for r in ('liam', 'guard', 'vered')] == [(10, 10, 10, []), (6, 6, 6, []), (8, 8, 8, [])]
    stored = GM.file_entries(b.state.art)
    assert stored['motion_report'] == b.report['motion_report']
    assert sorted(GM.paths_of(b.state.art)['planned']) == sorted(stored['motion_plan']) == ['guard', 'liam', 'street-fighter', 'vered']          # the page is told whom the plan covers
    assert any(line == 'ורד: ביקשתם 8, נקנו 8, הגיעו 8' for line in b.notes)


def test_a_clip_that_failed_is_said_per_character_with_its_reason(build, monkeypatch):
    def refuse(data, *, role, motion, **kw):
        if (role, motion) == ('guard', 'hit'):
            raise GM.VideoError('failed', 'no clean figure on green')
        return _quick(data, role=role, motion=motion, **kw)
    monkeypatch.setattr(Built, '__init__', _with_cut(refuse))
    b = build(MAX_BRIEF, MAX_ANSWER)
    row = next(r for r in b.report['motion_report'] if r['role'] == 'guard')
    assert [f['motion'] for f in row['failed']] == ['hit'] and 'no clean figure' in row['failed'][0]['reason'] and 'hit' in row['bought']
    assert any(line.startswith('שומר: ביקשתם 6, נקנו 6, הגיעו 5. חסרים: ספיגת פגיעה') for line in b.notes)


def _with_cut(cut):
    real = Built.__init__

    def init(self, request, answer, monkeypatch):
        keep = monkeypatch.setattr

        def setattr_(target, name, value, *a, **k):
            keep(target, name, cut if name == 'make_motion' else value, *a, **k)
        monkeypatch.setattr = setattr_
        try:
            real(self, request, answer, monkeypatch)
        finally:
            monkeypatch.setattr = keep
    return init


# ---- other briefs -------------------------------------------------------------------------------------------------------------------------------------------
GUARD = 'משחק הרפתקה ברחוב. הגיבור מרביץ אגרוף. יש שומר שחוסם, ובריון רגיל.'
JUMPERS = 'משחק פעולה: הגיבור בועט. כל האויבים יכולים לקפוץ. יש 2 שלבים.'
FOOTBALL = 'משחק כדורגל: חלוץ בועט לשער מול שוער. 2 שלבים.'
CROUCH = 'משחק פלטפורמה: הגיבורה רצה, קופצת ומתכופפת מתחת למכשולים. ארבעה שלבים.'
ENGLISH = 'A side-scrolling brawler. The knight can slash and block. The bandits only walk and swing their clubs. Two levels.'
SILENT = 'משחק על חקלאי שמגן על השדה מפני פולשים.'


def answer(*sprites, game=None, **more):
    return {'title': 't', 'lang': 'he', 'design_notes': 'n', 'code': game or code(buttons=("s.p.act('punch')",), hero=sprites[0]['role']), 'sprites': list(sprites), **more}


def test_a_guard_that_blocks_gets_a_block_and_the_other_enemy_does_not_and_asked_comes_first(build):
    b = build(GUARD, answer(who('liam', 'hero', ('punch',), 'הגיבור מרביץ אגרוף'), who('guard', 'enemy', ('block',), 'שומר שחוסם'), who('thug', 'enemy')))
    assert b.motions('guard') == {'idle', 'walk', 'strike-a', 'strike-b', 'hit', 'fall', 'block'}
    assert b.motions('thug') == {'idle', 'walk', 'strike-a', 'strike-b', 'hit', 'fall'}
    assert b.motions('liam') == {'idle', 'walk', 'strike-a', 'hit', 'fall'}
    assert set(b.clips[:2]) == {'liam-strike-a', 'guard-block'}          # what was asked, before anything that was not
    assert len(b.state.art.stages) == GA.STAGES          # the request states no number: as before


def test_every_enemy_can_jump(build):
    b = build(JUMPERS, answer(who('liam', 'hero', ('kick',), 'הגיבור בועט'), who('rat', 'enemy', ('jump',), 'כל האויבים יכולים לקפוץ'), who('bat', 'enemy', ('jump',), 'כל האויבים יכולים לקפוץ'),
                              game=code(buttons=("s.p.act('kick')",), hero='liam'), stage_count={'number': 2, 'quote': 'יש 2 שלבים'}))
    assert 'jump' in b.motions('rat') and 'jump' in b.motions('bat') and 'jump' not in b.motions('liam')
    assert len(b.state.art.stages) == 2


def test_a_football_game_is_bought_as_before(build):
    sprites = (who('striker', 'hero', ('kick',), 'חלוץ בועט לשער'), who('keeper', 'enemy'))
    b = build(FOOTBALL, answer(*sprites, game=code(buttons=("s.p.act('kick')",), hero='striker'), stage_count={'number': 2, 'quote': '2 שלבים'}))
    assert 'motion_plan' not in b.report and len(b.state.art.stages) == GA.STAGES and not b.notes[0].startswith('תוכנית')
    assert {'jump', 'get-up', 'run', 'idle', 'walk'} <= b.motions('keeper')
    assert 'WHICH VIDEOS ARE MADE' not in b.writer.calls[0]['user']


def test_a_platformer_with_a_crouching_hero(build):
    game = code(buttons=('s.p.jump()', "s.p.hold('crouch')"), hero='noa')
    b = build(CROUCH, answer(who('noa', 'hero', ('run', 'jump', 'crouch'), 'הגיבורה רצה, קופצת ומתכופפת'), game=game, stage_count={'number': 4, 'quote': 'ארבעה שלבים'}))
    assert b.motions('noa') == {'idle', 'walk', 'run', 'jump', 'crouch', 'hit', 'fall'}
    assert len(b.state.art.stages) == 4


def test_an_english_brief(build):
    game = code(buttons=("s.p.act('punch')", "s.p.hold('block')"), words=", words: ['punch']", hero='knight', lang='en')
    b = build(ENGLISH, {**answer(who('knight', 'hero', ('punch', 'block'), 'The knight can slash and block'), who('bandit', 'enemy', ('walk', 'punch'), 'The bandits only walk and swing their clubs'),
                                 game=game, stage_count={'number': 2, 'quote': 'Two levels'}), 'lang': 'en'})
    assert b.motions('knight') == {'idle', 'walk', 'strike-a', 'block', 'hit', 'fall'}
    assert b.motions('bandit') == {'idle', 'walk', 'strike-a', 'hit', 'fall'}
    assert b.count() == 11 and len(b.state.art.stages) == 2
    assert b.notes[0].startswith('The motion plan') and 'up to 11 character clips (estimated cost 1.65 USD)' in b.notes[0]


def test_a_brief_that_says_nothing_about_motions_gets_the_base_set_of_each_role(build, caplog):
    b = build(SILENT, answer(who('farmer', 'hero'), who('raider', 'enemy'), who('chief', 'boss', moves=BOSS_MOVES[:1])))
    assert b.motions('farmer') == {'idle', 'walk', 'strike-a', 'hit', 'fall'}
    assert b.motions('raider') == {'idle', 'walk', 'strike-a', 'strike-b', 'hit', 'fall'}
    assert b.motions('chief') == b.motions('raider') | {'move-lunge'}
    assert [r['fallback'] for r in b.report['motion_plan'].values()] == [None] * 3          # the model answered: nothing is asked
    assert len(b.state.art.stages) == GA.STAGES


@pytest.mark.parametrize('spoil', ['unverifiable', 'missing'])
def test_an_answer_that_cannot_be_checked_falls_back_loudly_to_the_base_set_never_to_nothing(build, caplog, spoil):
    foe = who('raider', 'enemy', ('jump',), 'האויבים קופצים גבוה')
    if spoil == 'missing':
        del foe['asked']
    with caplog.at_level(logging.ERROR, logger='omni.game_motion_plan'):
        b = build(SILENT, answer(who('farmer', 'hero'), foe, stage_count={'number': 2, 'quote': 'שני שלבים'}))
    assert b.motions('raider') == {'idle', 'walk', 'strike-a', 'strike-b', 'hit', 'fall'}
    assert b.report['motion_plan']['raider']['fallback'] and 'raider' in caplog.text and 'base set' in caplog.text
    assert any(line.startswith('raider:') and 'סט הבסיס' in line for line in b.notes)
    assert len(b.state.art.stages) == GA.STAGES          # a number of stages with words that are not in the request is not used


# ---- the pieces ---------------------------------------------------------------------------------------------------------------------------------------------
def test_a_version_made_before_the_plan_keeps_its_road():
    state = B.FreeState(build_id='b', art_plan=GA.ArtPlan(object(), None, video=desk(Venice())), owner=True)
    state.request = SILENT
    assert B._planning(state)
    state.art, state.restored = GA.ArtResult(report={'video': {}}), True
    assert not B._planning(state)
    state.art.report['motion_plan'] = {}
    assert B._planning(state)
    state.art_plan = GA.ArtPlan(object(), None)          # a game without video
    assert not B._planning(state)
    state.art_plan = GA.ArtPlan(object(), None, video=object())          # a video provider with no cap of clips (Google's): as before
    assert not B._planning(state)


def test_the_hero_is_bought_what_the_code_plays_and_a_sound_or_a_button_name_is_not_a_motion():
    game = "Studio.actor(g, 'a', { run: 300 }); g.audio.play('jump'); controls: { buttons: [{ name: 'special' }] }; input.pressed('block'); s.p.act('kick'); s.p.hold('win')"
    assert MP.hero_plays(game) == ['strike-b', 'win', 'run']
    assert MP.foe_words("Studio.foes(g, { words: ['punch', 'lunge'] })") == ['punch', 'lunge'] and MP.foe_words('Studio.foes(g)') == ['punch', 'kick']


def test_a_plan_of_an_earlier_round_is_never_taken_back():
    cast = {'a': {'human': True, 'moves': []}}
    first = MP.plan(cast, {'a': 'hero'}, "s.p.jump()", (), {})
    second = MP.plan(cast, {'a': 'hero'}, '', (), {}, first)
    assert 'jump' in first['a']['motions'] and second['a']['motions'] == first['a']['motions']


def test_the_server_names_the_motions_as_the_screen_does():
    app = (ROOT / 'omni_prod' / 'assets' / 'app.js').read_text(encoding='utf-8')
    tables = re.findall(r'characterMotionNames: \{(.*?)\} \}', app)
    assert len(tables) == 3
    for lang, table in zip(('he', 'en', 'ar'), tables):
        got = {a or b: c for a, b, c in re.findall(r"(?:'([a-z-]+)'|\b([a-z]+)): '([^']*)'", table + '}')}
        assert got == MP.NAMES[lang]
    assert all(set(MV.BASE) <= set(names) for names in MP.NAMES.values())


# ---- the kit: a motion the plan leaves out is never called, and nobody pops up from the ground -------------------------------------------------------------------
FIGURE = {'idle': [16, 8, True, None], 'walk': [12, 12, True, None], 'strike-a': [16, 10, False, 9], 'hit': [8, 8, False, None], 'fall': [16, 8, False, None]}


def test_a_character_with_no_get_up_video_takes_a_knockdown_standing_and_still_falls_when_he_is_out():
    r = node("""window.__art.planned = ['foe']; const g = world(M), a = A(g, 'foe', { x: 0, y: 0 }); a.hurt({ down: true }); out.down = a.down; out.shown = a.pose().state; const seen = new Set(); for (let i = 0; i < 300; i++) { step(g, a); seen.add(a.pose().state); } out.seen = [...seen].sort();
      a.place(0, 0); a.hurt({ out: true }); out.gone = [a.down, a.pose().state];
      const h = world(Object.assign({ 'get-up': [16, 8, False, null] }, M)), b = A(h, 'foe', { x: 0, y: 0 }); b.hurt({ down: true }); out.both = b.down;
      window.__art.planned = []; a.place(0, 0); a.hurt({ down: true }); out.unplanned = a.down;""".replace('False', 'false'), FIGURE)
    assert r == {'down': False, 'shown': 'hit', 'seen': ['hit', 'idle'], 'gone': [True, 'fall'], 'both': True, 'unplanned': True}


def test_the_opponents_strike_only_with_the_strikes_they_have_a_video_of():
    body = """window.__art.planned = ['foe']; const g = world(M); g.ownMotions = true; g.noteAct = () => {}; let r = 7; g.rand = () => (r = (r * 16807) % 2147483647) / 2147483647;
      const p = A(g, 'hero', { x: 400, y: 0, tall: 200 }), f = A(g, 'foe', { x: 700, y: 0, face: -1, tall: 200 }), gang = window.StudioPhysics.foes(g, { guard: 0 }); const said = {};
      for (let i = 0; i < 1800; i++) { g.time += DT; gang.step(DT, [f], p); p.update(DT); const ev = f.update(DT); if (ev.began) said[ev.began] = 1; } out.words = Object.keys(said).sort();"""
    assert node(body, FIGURE) == {'words': ['punch']}
    assert node(body, {**FIGURE, 'strike-b': [16, 10, False, 12]}) == {'words': ['kick', 'punch']}
    assert node(body.replace("['foe']", '[]'), FIGURE) == {'words': ['kick', 'punch']}          # a game without a plan is as before
