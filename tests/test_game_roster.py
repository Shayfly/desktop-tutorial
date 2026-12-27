"""A fighting game with a roster (the owner 2026-12-23: at least 8 fighters and a menu to choose one): what is bought, in which order, what happens when the money, the time or the room ends, and
what a stop, a repair and an edit do not buy again. Google is a local fake: tests/test_google_video.py's server behind the REAL provider and the REAL budget journal, or FakeVideo. No live call, no
money. The cutting of a clip is replaced here by its worst case in size (it is tested on real MP4s in tests/test_game_motion.py). NOT tested here: real Google clips and their real time.
The choosing screen: tests/test_game_roster_browser.py. Mutations: tests/negative_controls/game_roster.json."""
import io
import json
import re
import subprocess
import threading
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from omni_prod import game_lines as LI
from omni_prod import game_motion as GM
from omni_prod import game_motion_catalog as CAT
from omni_prod import game_roster as R
from omni_prod import game_studio_art as GA
from omni_prod import game_video as GV
from omni_prod.game_free import builder as B
from omni_prod.game_free import assemble, guard
from omni_prod.game_free.flag import repo_chars
from tests.test_game_free_sprites import GAME, SPRITES, Gateway, Transport, answer, provider
from tests.test_game_motion import FakeVideo, art_of
from tests.test_google_video import OK, Durable, desk, google  # noqa: F401  -- `google` is a fixture

REQUEST = 'משחק קרבות עם 8 לוחמים'
ROLES = [f'fighter-{n}' for n in range(1, 9)]
FIGHTERS = tuple((r, 'hero') for r in ROLES)
LOOKS = {r: f'a fighter number {n}' for n, r in enumerate(ROLES)}
WAVES = ['a flag waves', 'smoke rises', 'a crowd cheers', 'rain falls', 'lamps swing']
TWENTY_MILLION = repo_chars(True, {})              # the ceiling of the owner's account (OMNI_GAME_REPO_CHARS), read from the flag
EIGHT_MILLION = repo_chars(False, {})


def worst_cut(monkeypatch, seconds=0.0, strip=None, loop_mp4=None):
    """The cut of a clip at the most it may weigh, one at a time as in the real step; `seconds`: how long a cut takes; `strip`, `loop_mp4`: a real file instead, for
    a build whose repository checks its files."""
    def motion(data, *, role, motion, loop, in_place, **kw):
        time.sleep(seconds)
        return SimpleNamespace(strip=strip or b'x' * GM.STRIP_MAX_BYTES, frames=8, fw=200, fh=256, fps=10, loop=loop, src_h=100, ax=0.5, ref_h=100, pp=False, hit=3 if 'strike' in motion else None,
                               report={'role': role, 'motion': motion, 'frames': 8, 'fw': 200, 'fh': 256, 'fps': 10, 'loop': loop, 'src_h': 100, 'ax': 0.5, 'ref_h': 100, **({'hit_frame': 3} if 'strike' in motion else {})})

    def live(data, *, stage, **kw):
        time.sleep(seconds)
        return SimpleNamespace(mp4=loop_mp4 or b'x' * GM.BG_MAX_BYTES, report={'stage': stage})
    monkeypatch.setattr(GM, 'make_motion', motion)
    monkeypatch.setattr(GM, 'make_live_background', live)


def fight(monkeypatch, studio, *, art=None, limit=TWENTY_MILLION, stages=5, **kw):
    art = art_of(*FIGHTERS, stages=stages) if art is None else art
    GM.draw_videos(studio, art, looks=LOOKS, genre='fight', backgrounds=WAVES[:stages], chars_limit=limit, **kw)
    return art


PICTURES_WORST = (8 * GA.MAX_SPRITE_BYTES + 5 * GA.MAX_IMAGE_BYTES) * 4 // 3          # the 13 pictures of such a game at their byte caps, as text


def pictures(studio, n):
    for i in range(n):
        studio.provider.journal.begin(f'{studio.provider.journal.picture_prefix}p{i}', provider='google')


def levels(art):
    return [len(art.motions.get(r, {})) for r in ROLES]


# ---- who is a fighting game, and one set for everybody ----------------------------------------------------------------------------------------------------
@pytest.mark.parametrize('text', ['משחק קרבות עם 8 לוחמים', 'תבנה לי משחק מכות', 'משחק כמו מורטל קומבט', 'כמו סטריט פייטר', 'אחד על אחד בין לוחמים, קרב עד הסוף', 'a fighting game', 'like Street Fighter',
                                  'fighting game, choose your fighter and win', 'بدي لعبة قتال', 'לא משחק מרוצים אלא משחק מכות', 'משחק מכות בלי דם, עם 8 לוחמים', 'לא רק משחק מכות, גם סיפור',
                                  'משחק מכות עם בחירת לוחם, בלי בחירת זירה',
                                  # the second review of #933 (N2): each of these got no roster, in silence
                                  pytest.param('משחק קרבות עם 8 דמויות לבחירה', id='battle-choice'), 'משחק לחימה עם 8 דמויות לבחירה', pytest.param('משחק קרבות עם בחירת שחקן', id='battle-player'), 'משחק קרבות 8 לוחמים', 'משחק קרבות שמונה לוחמים', 'משחק קרבות רחוב עם 8 לוחמים',
                                  pytest.param('בלי פרסומות\nמשחק מכות עם 8 לוחמים לבחירה', id='line-break'), pytest.param('אין לי ניסיון ואני רוצה משחק מכות עם 10 לוחמים', id='no-experience'), 'I have no experience and I want a fighting game',
                                  pytest.param('משחק מכות עם 8 לוחמים בלי לבחור רמת קושי', id='no-level'), 'משחק קרב עם 8 לוחמים',
                                  pytest.param('במקום משחק מרוצים תבנה משחק מכות עם 8 לוחמים', id='instead'), 'instead of a racing game make a fighting game with 8 fighters',
                                  '2D fighter with 8 characters', 'versus fighter with 8 characters', 'משחק מלא של קרבות עם 8 לוחמים', 'משחק לחימה בסגנון טקן', 'why not make a fighting game with 8 fighters',
                                  'משחק קרבות - 8 לוחמים', 'משחק קרבות (8 לוחמים)', 'משחק קרבות ריאליסטי עם 8 לוחמים לבחירה', 'משחק קרבות שאפשר לבחור בו דמות', 'משחק קרבות ברחוב עם 8 לוחמים'])
def test_a_request_for_a_fighting_game_is_one(text):
    assert R.is_fight(text) and GM.genre_of(text) == 'fight'


@pytest.mark.parametrize('text', ['', None, 'משחק קרב חלל עם אסטרואידים', 'a tank war', 'משחק כדורגל', 'משחק פאזל, לא משחק מכות', 'a puzzle, not a fighting game', 'משחק יריות נגד זומבים', 'a space courier game'])
def test_another_request_is_not(text):
    assert not R.is_fight(text) and GM.genre_of(text) != 'fight'


# The review of #933 (B1): each of these was taken for a fighting game, and the owner would have paid for 61 clips of a game nobody asked for.
NOT_ASKED = ['אני לא רוצה משחק מכות אלא משחק מרוצים', 'אל תעשה משחק מכות, תעשה משחק פלטפורמה', "I don't want a fighting game", 'I don’t want a fighting game', 'משחק קרבות חלל', 'משחק קרבות טנקים',
             'choose a fighter jet and fly', 'משחק מכות בלי בחירת דמות', 'fighting game without character selection', 'משחק לחימה בטנקים', 'משחק קרבות בין חלליות',
             pytest.param('משחק קרבות עם טנקים ו-8 דמויות לבחירה', id='battle-tanks'), 'משחק קרבות חלל עם 8 דמויות לבחירה', 'משחק קרב', 'משחק מכות בלי לבחור', 'משחק מכות בלי דמויות לבחירה', 'אל תעשה לי משחק מכות',
             'משחק קרב כדורי שלג עם 8 דמויות', 'משחק קרב מגדלים עם 8 דמויות', 'a 2D fighter jet game', 'משחק קרבות ריקוד עם 8 דמויות לבחירה', 'משחק קרבות אוויריים עם לוחמים', 'משחק קרבות ימיים עם 8 לוחמים לבחירה', 'משחק קרבות קלפים עם 8 דמויות לבחירה', pytest.param('משחק קרבות בלי דמויות', id='battle-nobody')]


@pytest.mark.parametrize('text', NOT_ASKED)
def test_in_doubt_it_is_no_roster_and_the_model_is_told_exactly_what_it_was_told_before(text):
    assert not R.is_fight(text)
    s = B.FreeState(build_id='b9', art_plan=GA.ArtPlan(None, lambda x: x, video='studio'), owner=True)
    s.request, s.art = text, GA.ArtResult()
    told = B._sprite_note(s)
    s.request = 'a space courier game'
    of_its_kind = json.dumps(CAT.note(CAT.set_of(text)), ensure_ascii=False)[1:-1]          # the one sentence that depends on the kind of game (game_motion_catalog)
    assert json.dumps(told, ensure_ascii=False).replace(of_its_kind, '') == json.dumps(B._sprite_note(s), ensure_ascii=False) and 'fighting_game' not in told and B._fight(s) is None


def test_seven_motions_by_default_ten_by_the_parameter_and_no_other_number():
    assert R.FIGHT_SET == 7 and len(R.fight_motions()) == 7 and len(R.fight_motions(10)) == 10
    assert set(R.fight_motions(10)) - set(R.fight_motions(7)) == {'jump', 'block', 'win'}
    assert set(R.fight_motions(10)) <= set(R.DESCRIBE)
    for bad in (0, 8, '7'):
        with pytest.raises(ValueError):
            R.fight_motions(bad)


def test_an_opponent_and_a_boss_get_exactly_the_players_set_and_other_games_keep_theirs():
    assert {GM.motions_for(k, 'fight') for k in ('hero', 'enemy', 'boss')} == {R.fight_motions()} and GM.motions_for('obstacle', 'fight') == ()
    for genre in ('action', 'sport'):
        assert {k: GM.motions_for(k, genre) for k in ('hero', 'enemy', 'boss', 'npc')} == GM.MOTIONS


# ---- the whole game inside the money, the room and the time -------------------------------------------------------------------------------------------------
def test_eight_fighters_and_five_arenas_are_61_clips_inside_20_usd_and_20_million_characters(monkeypatch, google):  # noqa: F811
    """The real provider and the real journal of the build, with its cap of 20 USD and the 13 pictures already paid."""
    worst_cut(monkeypatch)
    studio = desk(google)
    pictures(studio, 13)
    art = fight(monkeypatch, studio, held_chars=PICTURES_WORST)
    assert levels(art) == [7] * 8 and sorted(art.live) == [0, 1, 2, 3, 4] and art.report['video']['clips'] == 61 == len(google.paid())
    assert not art.report['motions_failed'] and not art.report['live_failed'] and 'not_asked' not in art.report['video']
    spent = studio.provider.journal.spent_usd()
    assert spent == 13 * Decimal('0.0336') + 56 * Decimal('0.26') + 5 * Decimal('0.61') == Decimal('18.0468') and spent < GV.MAX_BUILD_USD == 20
    chars = sum(-(-len(data) * 4 // 3) for data, _mime in art.files.values())
    assert chars + PICTURES_WORST + GM.RESERVE_CHARS < TWENTY_MILLION and chars > EIGHT_MILLION - GM.RESERVE_CHARS       # and it does not fit the 8 million of this branch: it waits for #905's 20 million
    assert R.sentence(art) == ''


def test_the_61_clips_come_back_inside_the_1800_seconds_at_a_hundredth_of_the_time(monkeypatch):
    """The real order of work (three clips at a time, one cut at a time) at 1/100 of the time: 43 s for a clip of Google (an ESTIMATE) and 6 s for a cut (measured 4 to 5 s on 4 cores, 1280x720)."""
    worst_cut(monkeypatch, seconds=0.06)

    def clip(studio, *, role, seconds, **kw):
        time.sleep(0.43)
        return SimpleNamespace(data=b'', seconds=float(seconds), width=1280, height=720, quoted_usd=Decimal('0.26'), request_id=role, problems=(), reused=False)
    monkeypatch.setattr(GM, 'make_clip', clip)
    began = time.monotonic()
    art = fight(monkeypatch, 'studio', budget_s=18.0)
    took = time.monotonic() - began
    assert levels(art) == [7] * 8 and len(art.live) == 5 and took < 18, took


def test_ten_motions_do_not_fit_20_usd_and_nobody_gets_ahead(monkeypatch, google):  # noqa: F811
    """8 x 10 + 5 arenas: 80 x 0.26 + 5 x 0.61 = 23.85 USD. With 20 USD: the 7 rounds and the 5 arenas, then no round of the last three (each costs 2.08)."""
    worst_cut(monkeypatch)
    monkeypatch.setattr(R, 'FIGHT_SET', 10)
    studio = desk(google)
    pictures(studio, 13)
    art = fight(monkeypatch, studio)
    assert levels(art) == [7] * 8 and len(art.live) == 5 and len(google.paid()) == 61
    left = art.report['video']['not_asked']
    assert len(left) == 24 and Counter(x['motion'] for x in left) == {'jump': 8, 'block': 8, 'win': 8} and all('reason' in x for x in left)
    assert 'spend cap' in left[0]['reason'] and '2.08' in left[0]['reason']


def test_ten_motions_fit_30_usd_and_20_million_characters(monkeypatch, google):  # noqa: F811
    """What the owner was asked: only a calculation with another cap in this test, no cap is changed in the code."""
    worst_cut(monkeypatch)
    monkeypatch.setattr(R, 'FIGHT_SET', 10)
    studio = desk(google, cap=Decimal('30'))
    pictures(studio, 13)
    art = fight(monkeypatch, studio, held_chars=PICTURES_WORST)
    assert levels(art) == [10] * 8 and len(art.live) == 5 and studio.provider.journal.spent_usd() == Decimal('24.2868')


# ---- when something ends ------------------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize('cap', ['3', '5', '8', '12', '14'])
def test_when_the_money_ends_every_fighter_has_the_same_motions(monkeypatch, google, cap):  # noqa: F811
    worst_cut(monkeypatch)
    studio = desk(google, cap=Decimal(cap))
    art = fight(monkeypatch, studio)
    have = levels(art)
    assert len(set(have)) == 1 and studio.provider.journal.spent_usd() <= Decimal(cap), have
    made = have[0]
    assert set(art.motions.get('fighter-1', {})) == set(R.CORE[:made])
    assert len({tuple(sorted(art.motions.get(r, {}))) for r in ROLES}) == 1
    s = R.summary(art)
    assert s['least'] == s['most'] == made and all('spend cap' in why for f in s['fighters'].values() for why in f['missing'].values())
    assert '8 of 8 fighters miss' in R.sentence(art)


def test_when_the_repository_has_no_room_every_fighter_has_the_same_motions(monkeypatch):
    worst_cut(monkeypatch)
    monkeypatch.setattr(GM, 'make_clip', FakeVideo())
    art = fight(monkeypatch, 'studio', limit=6_000_000)
    have = levels(art)
    assert len(set(have)) == 1 and 0 < have[0] < 7
    assert 'no room in the repository' in art.report['video']['not_asked'][0]['reason']


def test_when_the_time_ends_the_fighters_are_at_most_one_motion_apart_and_what_was_not_sent_says_so(monkeypatch):
    worst_cut(monkeypatch)
    sent, lock = [], threading.Lock()

    def slow(studio, *, role, seconds, **kw):
        with lock:
            sent.append(role)
        time.sleep(0.05)
        return SimpleNamespace(data=b'', seconds=3.0, width=1280, height=720, quoted_usd=Decimal('0.26'), request_id=role, problems=(), reused=False)
    monkeypatch.setattr(GM, 'make_clip', slow)
    art = fight(monkeypatch, 'studio', budget_s=0.55)
    have = levels(art)
    assert max(have) - min(have) <= 1 and 0 < sum(have) < 56, have
    skipped = [x for x in art.report['motions_failed'] if not x['asked']]
    assert skipped and all('nothing was sent' in x['reason'] for x in skipped)
    asked = {GM._role_name(x['role'], x['motion']) for x in skipped}
    assert not asked & set(sent), 'a clip that was sent is reported as not sent'
    missing = R.summary(art)['fighters']['fighter-8']['missing']
    assert missing and all(missing.values())


def test_a_refused_strike_leaves_one_fighter_without_it_with_the_reason_and_nothing_in_its_place(monkeypatch):
    """What the fighter does instead is the owner's decision (asked 2026-12-23): today its standing motion plays, and the report and the summary the customer reads name the fighter and the motion."""
    real = GM.make_motion
    worst_cut(monkeypatch)
    made = GM.make_motion
    monkeypatch.setattr(GM, 'make_motion', lambda data, *, role, motion, **kw: (real if (role, motion) == ('fighter-3', 'strike-a') else made)(data, role=role, motion=motion, **kw))
    fake = FakeVideo(bad={'fighter-3-strike-a': 'still'})
    monkeypatch.setattr(GM, 'make_clip', fake)
    art = fight(monkeypatch, 'studio')
    assert levels(art) == [7, 7, 6, 7, 7, 7, 7, 7] and 'strike-a' not in art.motions['fighter-3']
    assert list(R.summary(art)['fighters']['fighter-3']['missing']) == ['strike-a'] and 'same picture' in R.summary(art)['fighters']['fighter-3']['missing']['strike-a']
    assert R.sentence(art) == '1 of 8 fighters miss some of their 7 motions (between 6 and 7 each): fighter-3: strike-a'
    asked = len(fake.calls)
    fight(monkeypatch, 'studio', art=art)
    assert len(fake.calls) == asked                             # a refused clip was paid for: it is not bought again


# ---- a stop, a second attempt, a repair and an edit ----------------------------------------------------------------------------------------------------------
def test_a_build_that_goes_on_after_a_stop_buys_only_what_is_missing(monkeypatch, google):  # noqa: F811
    """The first attempt dies with its memory; the journal and the store are what is left. The second one receives the paid clips again and buys the rest: one payment per clip."""
    from omni_prod.memory_adapters import MemoryArtifactStore
    worst_cut(monkeypatch)
    inner, store = Durable(), MemoryArtifactStore()
    first = desk(google, inner=inner, store=store)
    for motion in R.CORE[:2]:                                   # what the first attempt paid for before the stop: two rounds
        for role in ROLES:
            GV.make_clip(first, role=GM._role_name(role, motion), first_frame=(png(), 'image/png'), description='x', seconds=3, shows_person=False)
    assert len(google.paid()) == 16
    second = desk(google, inner=inner, store=store)
    art = fight(monkeypatch, second)
    assert levels(art) == [7] * 8 and len(art.live) == 5 and len(google.paid()) == 61
    assert second.provider.journal.spent_usd() == Decimal('17.61')


def test_what_is_already_paid_takes_no_money_from_the_rounds(monkeypatch, google):  # noqa: F811
    """A cap that holds exactly 3 rounds (6.24): the first attempt paid 2 of them. Counted twice, the third would not be asked."""
    worst_cut(monkeypatch)
    inner = Durable()
    cap = Decimal('6.24') + 5 * Decimal('0.0336')              # and the 5 pictures a repair may add
    first = desk(google, inner=inner, cap=cap)
    for motion in R.CORE[:2]:
        for role in ROLES:
            GV.make_clip(first, role=GM._role_name(role, motion), first_frame=(png(), 'image/png'), description='x', seconds=3, shows_person=False)
    art = fight(monkeypatch, desk(google, inner=inner, cap=cap))
    assert levels(art) == [3] * 8 and len(google.paid()) == 24


def test_clips_that_were_paid_are_collected_when_the_money_left_is_below_zero(monkeypatch, google):  # noqa: F811
    """The pictures a repair may still add are taken off the cap first, so a build that paid for its clips can have less than nothing left. A paid clip costs 0 and is never refused."""
    worst_cut(monkeypatch)
    inner = Durable()
    first = desk(google, inner=inner)
    assert levels(fight(monkeypatch, first)) == [7] * 8
    paid = len(google.paid())
    again = desk(google, inner=inner, cap=first.provider.journal.spent_usd() + Decimal('0.01'))
    assert R.money_left(again, 5) < 0
    assert levels(fight(monkeypatch, again)) == [7] * 8 and len(google.paid()) == paid


def png(kind='PNG'):
    out = io.BytesIO()
    Image.new('RGB', (64, 64), (0, 255, 0)).save(out, format=kind)
    return out.getvalue()


ENGLISH, provider_of = 'a fighting game', provider          # what the translation of a Hebrew request answers
FIGHT_GAME = GAME.replace('pilot', 'fighter-1').replace('init: function (g) {', "init: function (g) { g.state.roster = g.roster([" + ', '.join(f"{{role: '{r}', name: 'F{n}'}}" for n, r in enumerate(ROLES)) + "], {onFight: function (m) {}});", 1)
FIGHT_SPRITES = [{'role': r, 'kind': 'hero', 'look': look} for r, look in LOOKS.items()]


def fight_answer(**kw):
    a = answer(code=kw.pop('code', FIGHT_GAME), sprites_=kw.pop('sprites', FIGHT_SPRITES + [s for s in SPRITES if s['kind'] not in R.FIGHTER_KINDS]))
    a['backgrounds'] = WAVES
    return a


def build(monkeypatch, answers, request=REQUEST, video='studio', fake=None):
    fake = FakeVideo() if fake is None else fake
    monkeypatch.setattr(GM, 'make_clip', fake)
    worst_cut(monkeypatch, strip=png('WEBP'), loop_mp4=OK)
    s = B.FreeState(build_id='b9', art_plan=GA.ArtPlan(provider(Transport()), lambda x: x if x.isascii() else ENGLISH, video=video), owner=True)
    s.request = request
    gw = Gateway(answers)
    return s, gw, {f.path: f.content for f in B.FreeGenerator(gw, s).generate(None)}, fake


def test_a_build_of_a_fighting_game_draws_eight_fighters_and_carries_the_choosing_screen(monkeypatch):
    s, gw, files, fake = build(monkeypatch, [fight_answer()])
    page, art = files['index.html'], json.loads(files['.omni/art.json'])
    assert all(f'assets/148ai-sprite-{r}.png' in files for r in ROLES) and len(fake.calls) == 61
    assert assemble.ROSTER_BLOCK in page and page.index(assemble.ROSTER_BLOCK) < page.index('window.StudioRoster;')
    assert json.loads(page.split('window.__art = ')[1].split(';</script>')[0])['roster'] == ROLES
    assert art['video']['genre'] == 'fight' and art['video']['roster']['least'] == art['video']['roster']['most'] == 7
    told = json.dumps(gw.calls[0], default=str, ensure_ascii=False)
    assert 'FIGHTING GAME WITH A ROSTER' in told and 'g.state.roster.won()' in told
    assert all('punch' in c['prompt'] for c in fake.calls if c['role'].endswith('strike-a'))


def test_a_repair_and_an_edit_buy_no_motion_again_and_the_page_is_rebuilt_from_the_repository(monkeypatch):
    s, gw, files, fake = build(monkeypatch, [fight_answer(), fight_answer()])
    n = len(fake.calls)
    B.FreeRepairer(gw, s).repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'A', 'message': 'input_ignored'}])
    assert len(fake.calls) == n == 61
    paths = B.art_paths(files)                                   # the road of an edit: the page from the repository's own files, no provider
    assert paths['roster'] == ROLES and set(paths['motions']['fighter-8']) == set(R.CORE)
    notes = json.loads(files['.omni/design.json'])
    rebuilt = assemble.build_page(files['game.js'], title=notes['title'], lang=notes['lang'], art=paths)
    assert assemble.ROSTER_BLOCK in rebuilt and assemble.core(rebuilt) == assemble.core(files['index.html'])


@pytest.mark.parametrize('request_,video', [('a space courier game', 'studio'), (REQUEST, None)])
def test_another_game_and_another_account_are_untouched(monkeypatch, request_, video):
    """Not a fighting game, or a fighting game of an account without Google's videos: no word of the roster in what the model is told, no block in the page, the motions of before."""
    s, gw, files, fake = build(monkeypatch, [answer()], request=request_, video=video)
    told = json.dumps(gw.calls[0], default=str)
    assert 'fighting_game' not in told and 'ROSTER' not in told
    assert assemble.ROSTER_BLOCK not in files['index.html'] and '"roster"' not in files['index.html'].split('window.__art')[1].split('</script>')[0] and '"roster"' not in files['.omni/art.json']
    assert {c['role'] for c in fake.calls} == ({f'pilot-{m}' for m in GM.MOTIONS['hero']} if video else set())


OTHERS = [s for s in SPRITES if s['kind'] not in R.FIGHTER_KINDS]


@pytest.mark.parametrize('change,word', [('few', 'this answer has 5'), ('no-screen', "opens on the kit's choosing screen: call g.roster("), ('dragon', "not ['dragon']")])
def test_an_answer_with_fewer_fighters_without_the_screen_or_with_another_name_goes_back_to_the_model(monkeypatch, change, word):
    bad = {'few': {'sprites': FIGHT_SPRITES[:5] + OTHERS}, 'no-screen': {'code': GAME.replace('pilot', 'fighter-1')},
           'dragon': {'sprites': FIGHT_SPRITES + OTHERS + [{'role': 'dragon', 'kind': 'boss', 'look': 'a big dragon'}]}}[change]
    s, gw, files, fake = build(monkeypatch, [fight_answer(**bad), fight_answer()])
    assert len(gw.calls) == 2 and len(fake.calls) == 61
    with pytest.raises(B.InvalidFreeGame) as e:                  # and this is the ONLY thing wrong with the answer
        a = fight_answer(**bad)
        B._parse(a, 100_000, sprites_known=set(), fight={'hero_given': False, 'count': 8})
    assert len(e.value.problems) == 1 and word in e.value.problems[0]


def test_the_customer_on_the_photo_is_one_of_the_eight():
    seven = [{'role': r, 'kind': 'hero'} for r in ROLES[:7]]
    assert R.problems(seven, 'g.roster([])', hero_given=True) == [] and R.problems(seven, 'g.roster([])')
    assert R.roster_of(seven + [{'role': 'hero', 'kind': 'hero'}, {'role': 'coin', 'kind': 'collectible'}]) == ['hero'] + ROLES[:7]


def test_the_note_for_the_model_names_only_the_motions_that_are_bought(monkeypatch):
    seven = json.dumps(R.note(False))
    assert all(f'\\"{m}\\"' in seven for m in R.CORE) and '\\"block\\"' not in seven and 'no jump, guard or victory' in seven
    monkeypatch.setattr(R, 'FIGHT_SET', 10)
    assert '\\"block\\" the guard' in json.dumps(R.note(False))
    assert 'fighter-7' in R.note(True)['rule'] and 'fighter-8' not in R.note(True)['rule']


# ---- the time of a cut --------------------------------------------------------------------------------------------------------------------------------------
def _loop_key(im):
    """The rule of the green key, pixel by pixel, as it was written before it was computed at once."""
    out = []
    for r, g, b in zip(*[iter(im.convert('RGB').tobytes())] * 3):
        dom, a = g - max(r, b), 255
        if g > 90 and dom > 36:
            a = round(255 * min(1.0, max(0.0, 1 - (dom - 36) / 70)))
        if 0 < a < 255 or dom > 14:
            g = min(g, max(r, b) + 8)
        out.append((r, g, b, a))
    return out


def test_the_key_of_the_green_is_the_same_to_the_last_bit():
    """Every pair of green against the larger of red and blue, once led by red and once by blue, inside a green picture."""
    for lead in (0, 2):
        im = Image.new('RGB', (300, 300), (0, 255, 0))
        px = im.load()
        for g in range(256):
            for m in range(256):
                c = [m // 3, g, m // 3]
                c[lead] = m
                px[20 + g, 20 + m] = tuple(c)
        out = io.BytesIO()
        im.save(out, format='PNG')
        keyed = Image.open(io.BytesIO(GA.key_pose(out.getvalue(), out.getvalue()))).tobytes()
        assert keyed == bytes(v for p in _loop_key(im) for v in p)


def test_an_account_without_video_is_not_a_roster_build():
    s = B.FreeState(build_id='b9', art_plan=GA.ArtPlan(None, lambda x: x, video=None))
    s.request = REQUEST
    assert B._fight(s) is None
    s.art_plan = GA.ArtPlan(None, lambda x: x, video='studio')
    assert B._fight(s) == {'hero_given': False, 'count': 8}


def test_the_8_million_characters_of_the_flag_off_the_worst_case_is_two_motions_for_everybody(monkeypatch):
    """What a fighting game gets with OMNI_GAME_REPO_CHARS=off (8 million characters): fewer rounds, still the same for all."""
    worst_cut(monkeypatch)
    monkeypatch.setattr(GM, 'make_clip', FakeVideo())
    art = fight(monkeypatch, 'studio', limit=EIGHT_MILLION, held_chars=PICTURES_WORST)
    assert levels(art) == [2] * 8, (levels(art), len(art.live), art.report['video'].get('room_chars'))


# ---- the number the customer wrote ---------------------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize('text,count', [('משחק קרבות עם 4 לוחמים', 4), ('משחק מכות עם שני לוחמים', None), ('a fighting game with four fighters', 4), ('משחק קרבות עם עשרה לוחמים', 10), ('a fighting game', None),
                                        ('משחק קרבות מלא עם בחירת לוחם', None), ('לעבור 10 שלבים במשחק קרבות', None), ('a fighting game for 2 players', None)])
def test_the_number_of_fighters_is_the_customers_when_they_wrote_one(text, count):
    assert R.is_fight(text) and R.fighters_asked(text) == count


@pytest.mark.parametrize('text,count', [('בכל קרב שני לוחמים, ויש 10 לוחמים לבחירה', 10), ('2 fighters in each match, choose from 12 characters', 12), ('two fighters face off; a fighting game with 8 fighters', 8),
                                        ('אחד על אחד בין שני לוחמים', None), ('שנים עשר לוחמים', 12), ('שניים עשר לוחמים', 12), ('אחד עשר לוחמים', 11), ('שתים עשרה דמויות', 12), ('ארבעה שחקנים לבחירה', 4),
                                        ('4 unique characters', 4), ('8 fighters to choose from and 2 fighters in each fight', 8), ('2 לוחמים לבחירה', 2), ('a team of 3 fighters', None),
                                        ('4 fighters and then 6 fighters', None), ('עשרים לוחמים', 20), ('2 fighters to choose from', 2), ('twenty-four fighters', 24), ('שמונה-עשר לוחמים', 18), ('עשרים וארבעה לוחמים', 24), ('thirty fighters', 30),
                                        ('5 fighters in a row', None), ('4-6 fighters', 6), ('8-10 לוחמים', 10), ('8 לוחמים ו-10 שלבים', 8), ('2 players, 8 fighters', 8), ('משחק מכות ללא אלימות עם 4 לוחמים', 4), ('fighting game with no blood with 4 fighters', 4),
                                        ('אני לא רוצה משחק עם 3 לוחמים, אני רוצה 10 לוחמים', 10)])
def test_a_number_is_exact_only_when_it_is_clearly_the_number_to_choose_from(text, count):
    """The review of #933 (B2): the two of a duel, a number in each match and half of a Hebrew teen were taken for the roster."""
    assert R.fighters_asked(text) == count


# ---- the model that writes the game reads the request too ---------------------------------------------------------------------------------------------------
SON = 'הבן שלי אוהב משחקי מכות אבל אני רוצה משחק מרוצים'
PAIRS = 'משחק מכות, קודם 3 לוחמים לאימון ואחר כך 5 לוחמים בטורניר'          # two numbers: the words cannot tell which
OWNERS = 'משחק מכות כמו מורטל קומבט, לפחות 8 לוחמים, עם בחירה של איזה שחקן אני רוצה'
GARDEN = 'My son loves fighting games but I want something about gardens'


@pytest.mark.parametrize('text,said,roster,count,basis', [
    (SON, {'roster': False, 'fighters': None, 'quote': 'אני רוצה משחק מרוצים'}, False, None, 'model'),
    (SON, {'roster': False, 'fighters': None, 'quote': 'משחק כדורגל בבקשה'}, True, None, 'words'),                                   # words the customer never wrote prove nothing
    (SON, {'roster': False, 'fighters': None, 'quote': None}, True, None, 'words'),
    ('משחק מכות, 10 לוחמים לבחירה', {'roster': False, 'fighters': None, 'quote': 'משחק מכות, 10'}, True, 10, 'words'),               # the words are certain: the model cannot save itself the work
    ('משחק מכות, 10 לוחמים לבחירה', {'roster': True, 'fighters': 2, 'quote': '10 לוחמים לבחירה'}, True, 10, 'words'),
    (PAIRS, {'roster': True, 'fighters': 5, 'quote': '5 לוחמים בטורניר'}, True, 5, 'model'),
    (PAIRS, {'roster': True, 'fighters': 3, 'quote': '5 לוחמים בטורניר'}, True, None, 'words'),                          # a number that is not in its own quote
    (PAIRS, {'roster': True, 'fighters': 5, 'quote': 'יש 5 לוחמים לבחירה'}, True, None, 'words'),
    ('משחק מכות עם 6 לוחמים', {'roster': True, 'fighters': None, 'quote': None}, True, 6, 'words'),                                  # the number the customer wrote stands
    ('משחק מכות עם 6 לוחמים', {'roster': 'yes'}, True, 6, 'words'), ('משחק מכות עם 6 לוחמים', None, True, 6, 'words'),
    # the second review (N1): the model took back in silence what the customer wrote
    ('משחק מכות עם 20 לוחמים', {'roster': True, 'fighters': None, 'quote': None}, True, 20, 'words'),
    ('משחק מכות, 8 לוחמים ו-10 שלבים', {'roster': True, 'fighters': 10, 'quote': '10 שלבים'}, True, 8, 'words'),
    ('fighting game, 2 players, 8 fighters', {'roster': True, 'fighters': 2, 'quote': '2 players'}, True, 8, 'words'),
    ('fighting game, 2 players and a menu', {'roster': True, 'fighters': 2, 'quote': '2 players'}, True, None, 'words'),
    ('fighting game with 28 characters or 9 fighters', {'roster': True, 'fighters': 8, 'quote': '8 characters'}, True, None, 'words'),
    (OWNERS, {'roster': False, 'fighters': None, 'quote': 'משחק מכות'}, True, 8, 'words'),
    (OWNERS, {'roster': False, 'fighters': None, 'quote': 'עם בחירה של איזה'}, True, 8, 'words'),
    ('אני רוצה משחק מכות', {'roster': False, 'fighters': None, 'quote': 'אני רוצה משחק'}, True, None, 'words'),
    ('משחק מכות עם 8 לוחמים. אני רוצה גרפיקה יפה', {'roster': False, 'fighters': None, 'quote': 'אני רוצה גרפיקה יפה'}, True, 8, 'words'),
    (SON + ' עם 8 דמויות לבחירה', {'roster': False, 'fighters': None, 'quote': 'אני רוצה משחק מרוצים'}, False, None, 'model'),
    ('משחק מכות עם 8 לוחמים, בלי משחק פאזל', {'roster': False, 'fighters': None, 'quote': 'בלי משחק פאזל'}, True, 8, 'words'),
    (GARDEN, {'roster': False, 'fighters': None, 'quote': 'I want something about gardens'}, False, None, 'model'),
    # the third review (S1): a word of another game that describes an arena, a boss or a bonus stage took the roster away
    (OWNERS + '. אחת הזירות בחלל', {'roster': False, 'fighters': None, 'quote': 'אחת הזירות בחלל'}, True, 8, 'words'),
    (OWNERS + '. הבוס האחרון יורה כדורי אש', {'roster': False, 'fighters': None, 'quote': 'הבוס האחרון יורה כדורי אש'}, True, 8, 'words'),
    ('Build me a fighting game with 8 fighters. One arena is on a space station', {'roster': False, 'fighters': None, 'quote': 'One arena is on a space station'}, True, 8, 'words'),
    ('משחק מכות עם 8 לוחמים. שלב בונוס של נהיגה כמו במרוצים', {'roster': False, 'fighters': None, 'quote': 'שלב בונוס של נהיגה כמו במרוצים'}, True, 8, 'words'),
    ('fighting game with 8 fighters. The bonus stage is a racing game', {'roster': False, 'fighters': None, 'quote': 'The bonus stage is a racing game'}, True, 8, 'words'),
    ('a space fighting game with 8 fighters', {'roster': False, 'fighters': None, 'quote': 'a space fighting game'}, True, 8, 'words'),
    ('משחק מכות עם 8 לוחמים. ויש גם משחק מרוצים קטן', {'roster': False, 'fighters': None, 'quote': 'ויש גם משחק מרוצים קטן'}, True, 8, 'words'),
    ('Mortal Kombat with 8 fighters. One is from a card game', {'roster': False, 'fighters': None, 'quote': 'One is from a card game'}, True, 8, 'words'),
    ('משחק כמו מורטל קומבט. בסוף יש משחק זיכרון', {'roster': False, 'fighters': None, 'quote': 'בסוף יש משחק זיכרון'}, True, None, 'words'),
    ('I loved Mortal Kombat as a kid. Make me a trivia game about it, 8 characters to choose from', {'roster': False, 'fighters': None, 'quote': 'Make me a trivia game about it'}, False, None, 'model'),
    ('I like fighting games. Make a trivia game with 8 characters', {'roster': False, 'fighters': None, 'quote': 'Make a trivia game'}, False, None, 'model'),
    ('fun game, not a racing game, with 8 fighters: a fighting game', {'roster': False, 'fighters': None, 'quote': 'not a racing game'}, True, 8, 'words'),
    # (S2): a right "this is another game" was refused twice, and the build failed after two paid calls
    ('משחק טריוויה על מורטל קומבט', {'roster': False, 'fighters': None, 'quote': 'משחק טריוויה'}, False, None, 'model'),
    ('a trivia game about Street Fighter characters', {'roster': False, 'fighters': None, 'quote': 'a trivia game about Street Fighter'}, False, None, 'model'),
    ('משחק זיכרון עם דמויות של סטריט פייטר', {'roster': False, 'fighters': None, 'quote': 'משחק זיכרון עם דמויות'}, False, None, 'model'),
    ('משחק קרבות ריקוד עם 8 דמויות לבחירה', {'roster': False, 'fighters': None, 'quote': 'משחק קרבות ריקוד'}, False, None, 'model'),
    ('a trivia game about Street Fighter, 8 characters to choose from', {'roster': False, 'fighters': None, 'quote': 'trivia game'}, False, None, 'model')],
    ids=['another-game', 'invented-words', 'no-quote', 'declined-against-the-words', 'other-number-against-the-words', 'five', 'number-not-in-the-quote', 'invented-number', 'null', 'bad-answer', 'no-answer',
         'twenty-and-null', 'stages', 'players', 'players-alone', 'part-of-a-number', 'owner-declined', 'owner-choice-declined', 'cut-quote', 'only-a-wish', 'racing-with-characters', 'no-puzzle-game', 'gardens',
         'arena-in-space', 'fire-balls', 'space-station', 'bonus-stage', 'bonus-game', 'space-fighting', 'race-too', 'name-and-count', 'like-a-name', 'loved-as-a-kid', 'likes-fighting-games', 'race-no-puzzle', 'trivia', 'trivia-en', 'memory', 'dance', 'trivia-and-a-number'])
def test_the_models_reading_counts_only_with_the_customers_own_words(text, said, roster, count, basis):
    got = R.choice(text, said)
    assert (got['roster'], got['fighters'], got['basis']) == (roster, count, basis)


def test_a_request_the_model_says_is_another_game_is_built_as_that_game(monkeypatch):
    s, gw, files, fake = build(monkeypatch, [dict(answer(), fighting_game={'roster': False, 'fighters': None, 'quote': 'אני רוצה משחק מרוצים'})] * 2, request=SON)
    assert len(gw.calls) == 1 and assemble.ROSTER_BLOCK not in files['index.html'] and {c['role'] for c in fake.calls} == {f'pilot-{m}' for m in GM.MOTIONS['hero']}
    assert json.loads(files['.omni/art.json'])['video']['roster_choice']['roster'] is False
    assert behaviour(s)['roster_choice']['quote'] == 'אני רוצה משחק מרוצים' and not [p for p, text in files.items() if 'אני רוצה משחק מרוצים' in text and p.startswith('.omni/')]          # those files are served with the game
    told = json.loads(gw.calls[0]['user'])['sprite_art']['fighting_game']
    assert 'read_the_request_first' in told and 'g.poseRole(heroRole' in told['if_not_a_fighting_game']['poses']
    B.FreeRepairer(gw, s).repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'A', 'message': 'input_ignored'}])          # settled once: the repair round is not told of a roster again
    assert 'fighting_game' not in json.loads(gw.calls[1]['user'])['sprite_art']


def test_the_number_the_model_proved_is_enforced(monkeypatch):
    five = {'fighting_game': {'roster': True, 'fighters': 5, 'quote': '5 לוחמים בטורניר'}}
    s, gw, files, fake = build(monkeypatch, [dict(fight_answer(), **five), dict(fight_answer(sprites=FIGHT_SPRITES[:5] + OTHERS), **five)], request=PAIRS)
    assert len(gw.calls) == 2 and json.loads(files['index.html'].split('window.__art = ')[1].split(';</script>')[0])['roster'] == ROLES[:5]


def test_a_trivia_game_about_a_fighting_game_is_built_after_one_call(monkeypatch):
    s, gw, files, fake = build(monkeypatch, [dict(answer(), fighting_game={'roster': False, 'fighters': None, 'quote': 'a trivia game about Street Fighter'})], request='a trivia game about Street Fighter characters')
    assert len(gw.calls) == 1 and assemble.ROSTER_BLOCK not in files['index.html']


LONG_BRIEF = 'משחק מכות דו ממדי ברחובות העיר, כמו מורטל קומבט, עם 8 לוחמים ובחירה של איזה לוחם אני רוצה. ' + ' '.join(f'זירה מספר {n} היא שוק בשקיעה, עם דוכנים, אורות ואנשים שמביטים בקרב מהצד.' for n in range(20))
LONG_ENGLISH = 'A 2D street fighting game with eight fighters. ' + 'It goes through a neon street, a market at sunset and a roof above the city. ' * 30


def test_a_long_hebrew_brief_is_a_whole_fighting_game_and_every_request_opens_with_its_shortened_line(monkeypatch):
    """Production 2026-12-23: two real builds of the owner stopped before the first picture, because the English line of a long brief passed 400 characters. The whole road of a roster, on such a brief."""
    assert len(LONG_BRIEF) > 1200 and len(LONG_ENGLISH) > GA.GAME_ENGLISH_CHARS == 1500 and R.is_fight(LONG_BRIEF) and R.fighters_asked(LONG_BRIEF) == 8
    looks = [dict(x, look='A tall fighter in a red coat. ' + 'He has a scar, a wide belt and heavy boots. ' * 12) for x in FIGHT_SPRITES]
    asked = Transport()
    monkeypatch.setitem(globals(), 'provider', lambda _transport: provider_of(asked))
    monkeypatch.setitem(globals(), 'ENGLISH', LONG_ENGLISH)
    s, gw, files, fake = build(monkeypatch, [fight_answer(sprites=looks + OTHERS)], request=LONG_BRIEF)
    line = s.art.english
    assert 750 <= len(line) <= 1500 and LONG_ENGLISH.startswith(line) and LONG_ENGLISH[len(line)] == '.'
    assert len(gw.calls) == 1 and len(fake.calls) == 61 and json.loads(files['index.html'].split('window.__art = ')[1].split(';</script>')[0])['roster'] == ROLES and lines_of(s) == []
    assert all(line in c['prompt'] and len(c['prompt'].encode()) < 16_000 for c in fake.calls)
    assert all(3 <= len(x['look']) <= GA.MAX_LOOK_CHARS and x['look'].startswith('A tall fighter in a red coat. He has a scar') for x in s.sprites if R.is_fighter(x['role']))
    assert len(asked.calls) >= 13 and all(line in json.dumps(c) for c in map(str, asked.calls))


@pytest.mark.parametrize('request_,quote', [('משחק הרפתקאות עם דמויות ממורטל קומבט', 'משחק הרפתקאות'), ('משחק מסע עם 8 דמויות, באמצע יש משחק מכות קטן', 'משחק מסע עם 8 דמויות'),
                                             ('חידון על סטריט פייטר', 'חידון על סטריט פייטר'), ('an RPG with 8 characters, combat like Tekken', 'an RPG with 8 characters'),
                                             ('שחמט עם דמויות של מורטל קומבט', 'שחמט עם דמויות'), ('משחק הרפתקאות עם דמויות ממורטל קומבט', 'words nobody wrote')],
                         ids=['adventure', 'journey', 'quiz', 'rpg', 'chess', 'no-quote'])
def test_two_answers_in_a_row_that_say_another_game_build_that_game_and_the_customer_reads_it(monkeypatch, request_, quote):
    """The fourth review of #933: the words know only some kinds of games, and a right answer was refused until the build failed, after calls that were paid for."""
    assert R.is_fight(request_)
    s, gw, files, fake = build(monkeypatch, [dict(answer(), fighting_game={'roster': False, 'fighters': None, 'quote': quote})] * 2, request=request_)
    assert len(gw.calls) == 2 and assemble.ROSTER_BLOCK not in files['index.html'] and s.fight_choice['basis'] == 'model-twice'
    assert lines_of(s) == ['This game has no screen to choose a fighter.'] and not [p for p in files if p.startswith('.omni/') and quote in files[p]]


def test_one_answer_between_two_that_says_nothing_starts_the_count_again():
    s = B.FreeState(build_id='b9', art_plan=GA.ArtPlan(None, lambda x: x, video='studio'), owner=True)
    s.request, no = 'משחק הרפתקאות עם דמויות ממורטל קומבט', {'fighting_game': {'roster': False, 'fighters': None, 'quote': None}}
    assert B._read_fight(s, no)['roster'] is True
    for refused, roster in ((no, False), ({}, True), (no, False), ({'fighting_game': {'roster': True}}, True), (no, True)):          # after one that said there is a roster, never again
        B._refused_fight(s, refused)
        assert B._read_fight(s, no)['roster'] is roster


@pytest.mark.parametrize('request_,quote', [('כבר בנית לי משחק מרוצים. עכשיו אני רוצה משחק מכות עם 8 לוחמים', 'כבר בנית לי משחק מרוצים'), ('a trivia game about Street Fighter characters', 'a trivia game')], ids=['wrong', 'right'])
def test_every_time_the_model_turns_the_choosing_screen_off_the_customer_reads_it(monkeypatch, request_, quote):
    s, gw, files, fake = build(monkeypatch, [dict(answer(), fighting_game={'roster': False, 'fighters': None, 'quote': quote})], request=request_)
    assert len(gw.calls) == 1 and lines_of(s) == ['This game has no screen to choose a fighter.']


@pytest.mark.parametrize('words', ['choose a level ', '8 fighters in each ', 'no blood ', 'בלי לבחור רמה ', 'משחק קרבות חלל ', 'fighting game '], ids=['choose', 'count', 'not', 'choose-he', 'battles', 'fight'])
def test_a_long_request_is_read_in_a_moment(words):
    """45,000 characters with no punctuation took up to 109 seconds: every word was read against the whole text before it."""
    began = time.process_time()
    text = 'fighting game ' + words * (45_000 // len(words))
    R.is_fight(text), R.choice(text, {'roster': False, 'fighters': None, 'quote': 'fighting game'})
    assert time.process_time() - began < 2                         # 0.1 on a 4 core container


def test_a_not_that_stands_far_away_says_nothing_about_the_fighting_game():
    assert not R.is_fight('no ' + 'very ' * 10 + 'fighting game with 8 fighters') and R.is_fight('no ' + 'very ' * 100 + 'fighting game with 8 fighters')


def test_a_corrected_answer_cannot_drop_the_roster_to_get_through(monkeypatch):
    """The owner's own words, nearly: the answer with 3 fighters was refused, and the corrected one said "another game" and was accepted without a choosing screen."""
    three = dict(fight_answer(sprites=FIGHT_SPRITES[:3] + OTHERS), fighting_game={'roster': True, 'fighters': None, 'quote': None})
    out = dict(answer(), fighting_game={'roster': False, 'fighters': None, 'quote': 'משחק מכות'})
    with pytest.raises(ValueError, match='at least 8 fighters'):
        build(monkeypatch, [three, out], request=OWNERS)
    racing = SON + ' עם 8 דמויות לבחירה'                                 # the quote alone would be accepted in a first answer
    with pytest.raises(ValueError, match='at least 8 fighters'):
        build(monkeypatch, [three, dict(answer(), fighting_game={'roster': False, 'fighters': None, 'quote': 'אני רוצה משחק מרוצים'})], request=racing)


def test_four_asked_and_a_model_that_says_null_are_four(monkeypatch):
    s, gw, files, fake = build(monkeypatch, [dict(fighters(4), fighting_game={'roster': True, 'fighters': None, 'quote': None})], request='משחק מכות עם 4 לוחמים')
    assert len(gw.calls) == 1 and json.loads(files['index.html'].split('window.__art = ')[1].split(';</script>')[0])['roster'] == ROLES[:4]


# ---- what the customer is told, and a fighter without a picture ------------------------------------------------------------------------------------------------
def behaviour(s):
    """The build's behaviour row, as the evidence of the build keeps it."""
    stage = B.FreeProbeExecutor.__new__(B.FreeProbeExecutor)
    stage.state = s
    parent = B.FreeProbeExecutor.__mro__[1]
    real = parent.check
    parent.check = lambda self, **kw: setattr(self, 'last_behavior', {'status': 'PASS', 'summary': ''})
    try:
        stage.check(repository={}, spec=None, report=None)
    finally:
        parent.check = real
    return stage.last_behavior


def lines_of(s):
    """The line on the road the customer reads it: the build's behaviour row, then the function of the page that writes the "ready" message."""
    row = behaviour(s)
    src = (Path(__file__).resolve().parents[1] / 'omni_prod/assets/app.js').read_text(encoding='utf-8')
    ready = src[src.index("if (status === 'ready') { msg.className"):]
    assert 'gameLines(b.evidence)) msg.append(' in ready[:ready.index("else if (status === 'cancelled')")]
    fn = re.search(r'^function gameLines\(.*?^\}', src, re.S | re.M).group(0)
    out = subprocess.run(['node', '-e', f"{fn}\nconsole.log(JSON.stringify([gameLines({json.dumps({'behavior_acceptance': {'last': row}})}), gameLines({{}}), gameLines(null)]))"], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    shown, *empty = json.loads(out.stdout)
    assert empty == [[], []]
    return shown


def fighters(n):
    roles = [f'fighter-{i}' for i in range(1, n + 1)]
    game = GAME.replace('pilot', 'fighter-1').replace('init: function (g) {', 'init: function (g) { g.state.roster = g.roster([' + ', '.join(f"{{role: '{r}', name: 'F{i}'}}" for i, r in enumerate(roles)) + '], {onFight: function (m) {}});', 1)
    return fight_answer(code=game, sprites=[{'role': r, 'kind': 'hero', 'look': f'a fighter number {i}'} for i, r in enumerate(roles)] + OTHERS)


@pytest.mark.parametrize('said_by_model', [None, {'roster': True, 'fighters': None, 'quote': None}], ids=['no-answer', 'null'])
def test_twenty_asked_are_twelve_and_the_customer_reads_it(monkeypatch, said_by_model):
    s, gw, files, fake = build(monkeypatch, [dict(fighters(12), fighting_game=said_by_model, lang='he', code=fighters(12)['code'].replace("lang: 'en'", "lang: 'he'"))], request='משחק מכות עם 20 לוחמים')
    said = json.loads(files['.omni/art.json'])['video']['roster_choice']
    assert (said['fighters'], said['most_in_a_game']) == (20, 12)
    assert lines_of(s) == ['ביקשתם 20 לוחמים. במשחק אחד יש מקום ל-12 לכל היותר, ולכן יש במשחק 12 לוחמים.']


def late(monkeypatch, rounds, role='fighter-8'):
    """The picture of one fighter is not back when the time of the pictures ends, `rounds` times."""
    real, seen = GA.run_sprites, []

    def run(plan, art, *, build_id, sprites, **limits):
        now = [x for x in sprites if x['role'] != role or len(seen) >= rounds]
        if len(now) < len(sprites):
            seen.append(role)
            GA._role(art, role, 'hero', reason='not done within the art budget of 240 s of this round')
        return real(plan, art, build_id=build_id, sprites=now) if now else art
    monkeypatch.setattr(GA, 'run_sprites', run)


def refuse(monkeypatch, *, motions=(), stages=(), everything=False):
    real, live = GM.make_motion, GM.make_live_background

    def motion(data, *, role, motion, **kw):
        if everything or (role, motion) in motions:
            raise GM.VideoError('the hand left the picture')
        return real(data, role=role, motion=motion, **kw)

    def loop(data, *, stage, **kw):
        if everything or stage in stages:
            raise GM.VideoError('the loop does not close')
        return live(data, stage=stage, **kw)
    monkeypatch.setattr(GM, 'make_motion', motion)
    monkeypatch.setattr(GM, 'make_live_background', loop)


@pytest.mark.parametrize('request_', [REQUEST, 'a space courier game'])
@pytest.mark.parametrize('lost,lines', [
    ({}, []),
    ({'motions': 1}, ['One movement of a character is missing from the game.']),
    ({'motions': 2, 'stages': (0,)}, ['2 movements of characters are missing from the game.', 'One background stayed a picture without movement.']),
    ({'stages': (0, 1)}, ['2 backgrounds stayed pictures without movement.']),
    ({'everything': True}, ['The characters and the backgrounds of the game are pictures without movement.'])],
    ids=['nothing', 'one', 'two-and-a-stage', 'two-stages', 'all'])
def test_what_a_game_misses_of_its_videos_is_in_the_message_the_customer_reads(monkeypatch, request_, lost, lines):
    """The warnings of #905 were in the build's evidence only: no screen shows it. Every game with videos, not only a fight; a game that misses nothing has no line."""
    role = 'fighter-1' if request_ == REQUEST else 'pilot'
    lost = dict(lost, motions=[(role, 'hit'), (role, 'walk')][:lost['motions']]) if 'motions' in lost else lost
    setup = worst_cut

    def cut_then_refuse(mp, **kw):
        setup(mp, **kw)
        refuse(mp, **lost)
    monkeypatch.setitem(globals(), 'worst_cut', cut_then_refuse)
    s, gw, files, fake = build(monkeypatch, [fight_answer() if request_ == REQUEST else dict(answer(), backgrounds=WAVES)], request=request_)
    assert lines_of(s) == lines


def test_a_background_named_after_the_last_video_step_is_not_said_to_be_missing(monkeypatch):
    """A round of the pictures takes a new plan from the model and no video step runs after it: the stage that was meant to stand still was asked of nobody."""
    s, gw, files, fake = build(monkeypatch, [dict(answer(), backgrounds=WAVES[:1] + [None] + WAVES[2:])], request='a space courier game')
    assert lines_of(s) == [] and 1 not in s.art.live
    s.backgrounds = list(WAVES)
    assert lines_of(s) == []


def test_a_game_without_videos_has_no_line_and_the_lines_exist_in_every_language(monkeypatch):
    s, gw, files, fake = build(monkeypatch, [answer()], request='a space courier game', video=None)
    assert lines_of(s) == [] and 'customer_lines' not in files['.omni/art.json']
    assert set(LI.LINES['he']) == set(LI.LINES['en']) == set(LI.LINES['ar']) and set(LI.LINES) == set(B.LANGS)


def test_a_late_picture_is_asked_once_more_and_then_the_game_is_whole(monkeypatch):
    late(monkeypatch, 1)
    s, gw, files, fake = build(monkeypatch, [fight_answer()])
    assert len(fake.calls) == 61 and '"roster_gone"' not in files['index.html'] and lines_of(s) == []


def test_a_fighter_without_a_picture_cannot_be_chosen_and_the_reason_is_kept_and_said(monkeypatch):
    late(monkeypatch, 2)
    s, gw, files, fake = build(monkeypatch, [fight_answer(), fight_answer()])
    page_art = json.loads(files['index.html'].split('window.__art = ')[1].split(';</script>')[0])
    assert page_art['roster'] == ROLES[:7] and page_art['roster_gone'] == ['fighter-8'] and not [c for c in fake.calls if c['role'].startswith('fighter-8')]
    seen = json.loads(files['.omni/art.json'])['video']['roster']
    assert seen['not_offered'] == ['fighter-8'] and set(seen['fighters']['fighter-8']['missing'].values()) == {'no picture of this fighter: not done within the art budget of 240 s of this round'}
    assert lines_of(s) == ['One fighter is not in the game because no picture of it was received. There are 7 fighters to choose from.']
    assert (lambda a: (a['roster'], a['roster_gone']))(B.art_paths(files)) == (ROLES[:7], ['fighter-8'])                   # the road of an edit says the same
    got = {f.path: f.content for f in B.FreeRepairer(gw, s).repair(spec=None, repo_summary={}, failures=[{'acceptance_id': 'A', 'message': 'input_ignored'}])}       # a later round brings it back
    assert json.loads(got['index.html'].split('window.__art = ')[1].split(';</script>')[0])['roster'] == ROLES and len(fake.calls) == 61 and lines_of(s) == []


@pytest.mark.parametrize('text', ['משחק מכות עם גיבור אחד', 'a fighting game with one hero', 'משחק קרבות עם לוחם אחד'])
def test_one_hero_with_nobody_to_choose_stays_the_game_it_was(text):
    assert not R.is_fight(text)


def test_one_of_many_and_one_on_one_are_still_a_roster():
    assert R.is_fight('משחק קרבות, לבחור לוחם אחד מתוך שמונה') and R.is_fight('משחק מכות של לוחם אחד על אחד')


@pytest.mark.parametrize('have,ok', [(3, False), (4, True), (5, False)])
def test_four_asked_are_exactly_four(have, ok):
    rows = [{'role': f'fighter-{n + 1}', 'kind': 'hero'} for n in range(have)]
    assert (R.problems(rows, 'g.roster([])', count=4) == []) is ok
    assert 'exactly 4 fighters' in R.note(False, 4)['rule'] and 'fighter-4' in R.note(False, 4)['rule'] and 'fighter-5' not in R.note(False, 4)['rule']


def test_more_than_a_game_can_have_is_said_and_not_cut_in_silence():
    assert 'the customer asked for 20; 12 is the most' in R.note(False, 20)['rule']


# ---- a refused strike: one value, three answers ----------------------------------------------------------------------------------------------------------------
def refused(monkeypatch, rule, first_only=False):
    if rule:
        monkeypatch.setattr(GM, 'AFTER_REFUSAL', rule)
    real = GM.make_motion
    monkeypatch.setattr(GM, 'make_clip', FakeVideo())
    worst_cut(monkeypatch)
    made, seen = GM.make_motion, []

    def cut(data, *, role, motion, **kw):
        if (role, motion) == ('fighter-3', 'strike-a'):
            seen.append(role)
            if not first_only or len(seen) == 1:
                raise GM.VideoError('the hand left the picture')
        return made(data, role=role, motion=motion, **kw)
    monkeypatch.setattr(GM, 'make_motion', cut)
    assert real is not cut
    art = fight(monkeypatch, 'studio')
    return art, [c['role'] for c in GM.make_clip.calls if c['role'].startswith('fighter-3-strike-a')]


def test_by_default_a_refused_strike_is_not_asked_again_and_has_no_stand_in(monkeypatch):
    art, asked = refused(monkeypatch, None)
    assert GM.AFTER_REFUSAL == 'stand' and asked == ['fighter-3-strike-a'] and 'strike-a' not in GM.paths_of(art)['motions']['fighter-3']


def test_with_other_strike_the_page_plays_the_strike_he_has_and_the_report_still_says_what_is_missing(monkeypatch):
    art, asked = refused(monkeypatch, 'other-strike')
    paths = GM.paths_of(art)
    assert len(asked) == 1 and paths['motions']['fighter-3']['strike-a']['path'] == 'assets/148ai-motion-fighter-3-strike-b.webp'
    assert R.summary(art)['fighters']['fighter-3']['missing'].keys() == {'strike-a'}
    monkeypatch.setattr(GM, 'AFTER_REFUSAL', 'stand')                          # an edit much later keeps the page this build made, whatever the value is then
    doc = {'roles': art.report['roles'], **GM.file_entries(art)}
    assert GM.paths_from_file(json.loads(json.dumps(doc)), art.files)['motions']['fighter-3']['strike-a']['path'].endswith('strike-b.webp')
    assemble._check_video_art(paths)
    with pytest.raises(ValueError):                                             # only a strike, and only in a fighting game
        assemble._check_video_art({k: v for k, v in paths.items() if k != 'roster'})


@pytest.mark.parametrize('first_only,has', [(True, 7), (False, 6)])
def test_with_again_the_strike_is_bought_once_more_as_a_new_clip_and_never_a_third_time(monkeypatch, first_only, has):
    art, asked = refused(monkeypatch, 'again', first_only)
    assert asked == ['fighter-3-strike-a', 'fighter-3-strike-a-again'] and len(art.motions['fighter-3']) == has and art.report['video']['clips'] == 62
    assert (R.sentence(art) == '') is first_only


def test_an_unknown_value_is_an_error():
    with pytest.raises(ValueError, match='AFTER_REFUSAL'):
        GM.stand_ins({}, 'maybe')


def test_the_motions_of_a_genre_are_a_row_of_one_table(monkeypatch):
    assert set(R.GENRES) == {'fight'} and all(set(s) <= set(R.GENRES['fight']['describe']) for s in R.GENRES['fight']['sets'].values())


# ---- the owner's stop, and the one time budget of the build ----------------------------------------------------------------------------------------------------
class Stopped(BaseException):
    """What BuildControl.checkpoint raises here."""


class Asking(FakeVideo):
    """FakeVideo that asks `may_buy` before it sells, as game_video.make_clip does."""

    def __call__(self, studio, *, may_buy, **kw):
        if why := may_buy():
            raise GM.ProviderError('held', why)
        return super().__call__(studio, **kw)


def test_a_stop_in_the_middle_leaves_the_fighters_equal_and_the_next_round_buys_only_what_is_missing(monkeypatch):
    fake = Asking()
    worst_cut(monkeypatch)
    monkeypatch.setattr(GM, 'make_clip', fake)
    art = art_of(*FIGHTERS, stages=5)

    def stop():
        if len(fake.calls) >= 20:
            raise Stopped()
    with pytest.raises(Stopped):
        fight(monkeypatch, 'studio', art=art, stop=stop)
    got, bought = levels(art), len(fake.calls)
    assert 20 <= bought <= 23 and max(got) - min(got) <= 1, (bought, got)
    failed = art.report['motions_failed']
    assert len(failed) == 56 - sum(got) and all('stopped' in x['reason'] for x in failed) and sum(x['asked'] is False for x in failed) >= 30, failed
    fight(monkeypatch, 'studio', art=art)
    asked = Counter(c['role'] for c in fake.calls)
    assert levels(art) == [7] * 8 and not art.report['motions_failed'] and len(asked) == 61 and sum(asked.values()) <= 61 + 3          # at most the three in flight at the stop are asked again (the provider's journal gives them back)


def test_the_video_time_is_one_for_all_the_rounds_of_a_build(monkeypatch):
    fake = Asking()
    worst_cut(monkeypatch)
    monkeypatch.setattr(GM, 'make_clip', fake)
    monkeypatch.setattr(GM, 'COLLECT_S', 5.0)
    art = art_of(*FIGHTERS, stages=5)
    art.video_seconds = 1800.0
    fight(monkeypatch, 'studio', art=art)
    assert fake.calls == [] and levels(art) == [0] * 8 and len(art.report['motions_failed']) == 56
    assert all(x['asked'] is False and 'used up' in x['reason'] for x in art.report['motions_failed'])


def test_the_ceiling_a_build_counts_on_is_the_owners(monkeypatch):
    seen = {}
    real = GM.draw_videos
    monkeypatch.setattr(GM, 'draw_videos', lambda *a, **kw: (seen.update(kw), real(*a, **kw))[1])
    build(monkeypatch, [fight_answer()])
    assert seen['chars_limit'] == TWENTY_MILLION == 20_000_000


def test_after_a_restart_with_the_video_time_used_up_what_was_paid_is_collected_and_nothing_new_is_sent(monkeypatch, google):  # noqa: F811
    from omni_prod.memory_adapters import MemoryArtifactStore
    worst_cut(monkeypatch)
    inner, store = Durable(), MemoryArtifactStore()
    first = desk(google, inner=inner, store=store)
    fight(monkeypatch, first, art=art_of(*FIGHTERS, stages=0), stages=0, limit=6_000_000)
    paid = len(google.paid())
    assert paid % 8 == 0 and 0 < paid < 56
    art = art_of(*FIGHTERS, stages=5)                                     # a new process: nothing in memory, only the journal
    fight(monkeypatch, desk(google, inner=inner, store=store), art=art, time_left=lambda: 0.0)
    assert levels(art) == [paid // 8] * 8 and len(google.paid()) == paid
    assert all(x['asked'] is False for x in art.report['motions_failed']) and len(art.report['motions_failed']) == 56 - paid


def test_the_loops_are_reported_by_stage_whichever_came_back_first(monkeypatch):
    """Found by tests/test_game_free_motion.py once the key of a picture became fast: the second stage's loop was back before the first's, and .omni/art.json listed them [1, 0]."""
    worst_cut(monkeypatch)
    second = threading.Event()

    class Late(FakeVideo):
        def __call__(self, studio, *, role, **kw):
            if role.startswith('stage-0'):
                assert second.wait(20)
                time.sleep(0.3)
            clip = super().__call__(studio, role=role, **kw)
            if role.startswith('stage-1'):
                second.set()
            return clip
    monkeypatch.setattr(GM, 'make_clip', Late())
    art = art_of(stages=2)
    GM.draw_videos('studio', art, looks={}, backgrounds=WAVES[:2], chars_limit=TWENTY_MILLION)
    assert [x['stage'] for x in art.report['live']] == [0, 1]
