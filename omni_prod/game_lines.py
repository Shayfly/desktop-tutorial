"""What the customer reads in the "ready" message of a game when it has less than was asked. Every sentence is here, in one table, so its wording is changed in one place.

The road: game_free/builder.FreeProbeExecutor puts the lines on the build's behaviour row (customer_lines), the build's status carries them, and assets/app.js (gameLines) writes them under
"ready". A game with nothing missing has no line. No technical word and no reason of a machine: those are in .omni/art.json and in the build's evidence.
One exception (the second review of the Google backgrounds, 2026-12-27): a missing VENICE_API_KEY1 that left characters without motion is named.
Tests: tests/test_game_roster.py. Mutations: tests/negative_controls/game_roster.json."""
from __future__ import annotations

from . import game_moves as MV
from . import game_roster as R

LINES = {
    'he': {'most': 'ביקשתם {asked} לוחמים. במשחק אחד יש מקום ל-{most} לכל היותר, ולכן יש במשחק {have} לוחמים.',
           'one_gone': 'לוחם אחד לא נכנס למשחק, כי לא התקבלה לו תמונה. אפשר לבחור מבין {have} לוחמים.',
           'gone': '{gone} לוחמים לא נכנסו למשחק, כי לא התקבלו להם תמונות. אפשר לבחור מבין {have} לוחמים.',
           'no_choosing': 'במשחק הזה אין מסך לבחירת לוחם.',
           'no_videos': 'הדמויות והרקעים במשחק הם תמונות בלי תנועה.',
           'no_video': 'במשחק הזה לא נוצרה תנועה מווידאו לדמויות ולרקעים.',
           'slides': 'יש במשחק דמות בלי הליכה וריצה: כשהיא זזה היא תיראה כאילו היא מחליקה.', 'dead_button': 'יש במשחק כפתור פעולה שלחיצה עליו לא תראה שום תנועה.',
           'input_locked': 'אחרי לחיצה על כפתור פעולה הדמות נעצרת לרגע ולא מגיבה לג\'ויסטיק.',
           'fighter_under_controls': 'כשהטלפון לרוחב הדמות יכולה ללכת אל מתחת לג\'ויסטיק או לכפתורים ולהיעלם.',
           'hero_too_small': 'כשהטלפון מוחזק לרוחב, הדמות הראשית קטנה מהמומלץ.', 'hero_too_big': 'כשהטלפון מוחזק לרוחב, הדמות הראשית גדולה מהמומלץ.',
           'one_motion': 'תנועה אחת של דמות חסרה במשחק.', 'motions': '{n} תנועות של דמויות חסרות במשחק.',
           'one_still': 'רקע אחד נשאר תמונה בלי תנועה.', 'stills': '{n} רקעים נשארו תמונות בלי תנועה.'},
    'en': {'most': 'You asked for {asked} fighters. One game has room for {most} at most, so this game has {have} fighters.',
           'one_gone': 'One fighter is not in the game because no picture of it was received. There are {have} fighters to choose from.',
           'gone': '{gone} fighters are not in the game because no pictures of them were received. There are {have} fighters to choose from.',
           'no_choosing': 'This game has no screen to choose a fighter.',
           'no_videos': 'The characters and the backgrounds of the game are pictures without movement.',
           'no_video': 'No video movement was made for the characters and the backgrounds of this game.',
           'slides': 'A character of the game has no walking and no running: when it moves it will look like it slides.', 'dead_button': 'The game has an action button that shows no movement when pressed.',
           'input_locked': 'After a press on an action button the character does not answer the stick for a moment.',
           'fighter_under_controls': 'On a phone held sideways the character can walk under the stick or the buttons and be hidden.',
           'hero_too_small': 'On a phone held sideways the main character is smaller than recommended.', 'hero_too_big': 'On a phone held sideways the main character is larger than recommended.',
           'one_motion': 'One movement of a character is missing from the game.', 'motions': '{n} movements of characters are missing from the game.',
           'one_still': 'One background stayed a picture without movement.', 'stills': '{n} backgrounds stayed pictures without movement.'},
    'ar': {'most': 'طلبتم {asked} مقاتلًا. تتسع اللعبة الواحدة لـ {most} على الأكثر، ولذلك عدد المقاتلين في اللعبة {have}.',
           'one_gone': 'مقاتل واحد غير موجود في اللعبة لأننا لم نحصل على صورة له. عدد المقاتلين المتاحين للاختيار {have}.',
           'gone': 'عدد المقاتلين غير الموجودين في اللعبة {gone}، لأننا لم نحصل على صور لهم. عدد المقاتلين المتاحين للاختيار {have}.',
           'no_choosing': 'لا توجد في هذه اللعبة شاشة لاختيار مقاتل.',
           'no_videos': 'الشخصيات والخلفيات في اللعبة صور بلا حركة.',
           'no_video': 'لم تُصنع في هذه اللعبة حركة فيديو للشخصيات ولا للخلفيات.',
           'slides': 'في اللعبة شخصية بلا حركة مشي ولا جري: عندما تتحرك ستبدو كأنها تنزلق.', 'dead_button': 'في اللعبة زر حركة لا تظهر أي حركة عند الضغط عليه.',
           'input_locked': 'بعد الضغط على زر الفعل تتوقف الشخصية للحظة ولا تستجيب لعصا التحكم.',
           'fighter_under_controls': 'عند إمساك الهاتف بالعرض يمكن للشخصية أن تمشي تحت عصا التحكم أو الأزرار وتختفي.',
           'hero_too_small': 'عند إمساك الهاتف بالعرض تكون الشخصية الرئيسية أصغر من الموصى به.', 'hero_too_big': 'عند إمساك الهاتف بالعرض تكون الشخصية الرئيسية أكبر من الموصى به.',
           'one_motion': 'حركة واحدة لإحدى الشخصيات ناقصة في اللعبة.', 'motions': 'عدد حركات الشخصيات الناقصة في اللعبة: {n}.',
           'one_still': 'خلفية واحدة بقيت صورة بلا حركة.', 'stills': 'عدد الخلفيات التي بقيت صورًا بلا حركة: {n}.'},
}


def fighters(art, lang: str) -> list:
    """When the game has fewer fighters than was asked: more than a game can hold, or a picture that did not come. [] when nothing is missing."""
    words, seen = LINES[lang], R.on_screen(art.report.get('roles'), R.pictured(art))
    asked, gone, have = (art.report.get('roster_choice') or {}).get('fighters'), len(seen.get('roster_gone', [])), len(seen['roster'])
    out = [words['most'].format(asked=asked, most=R.ROSTER_MAX, have=have)] if asked is not None and asked > R.ROSTER_MAX else []
    return out + ([words['one_gone' if gone == 1 else 'gone'].format(gone=gone, have=have)] if gone else [])


def choosing(art, lang: str) -> list:
    """When the request speaks of a fighting game and the model said that it is another one: said every time, so a wrong reading is seen by the customer and is never silent."""
    choice = art.report.get('roster_choice') or {}
    return [LINES[lang]['no_choosing']] if choice.get('roster') is False and str(choice.get('basis')).startswith('model') else []


def videos(art, lang: str, backgrounds) -> list:
    """When a movement of a character or a moving background that this game was to have is not in it, for whatever reason (refused, not bought, no answer). It is counted from what the game holds, not
    from the failures of a round: one that a later round brought is not missing. [] when the step of the videos never ran."""
    if not art.report.get('video'):
        return []
    genre = art.report['video'].get('genre') or ('fight' if art.roster else 'action')
    kinds = {r['role']: r.get('kind') for r in art.report.get('roles') or ()} | ({'hero': 'hero'} if art.hero else {})
    motions = [m in art.motions.get(role, {}) for role in R.pictured(art) for m in MV.wanted(art.report, role, kinds.get(role), genre)]
    moving = [n in art.live for n, what in enumerate(backgrounds or ()) if what and n < len(art.stages)]
    words, gone, still = LINES[lang], motions.count(False), moving.count(False)
    if gone + still and not any(motions + moving):
        return [words['no_videos']]
    return ([words['one_motion' if gone == 1 else 'motions'].format(n=gone)] if gone else []) + ([words['one_still' if still == 1 else 'stills'].format(n=still)] if still else [])


def looks_broken(art, lang: str, code: str) -> list:
    """What will look broken on the screen, said first: a person who will slide, a button that shows nothing."""
    if not art.report.get('video'):
        return []
    words = LINES[lang]
    return ([words['slides']] if MV.slides(art) else []) + ([words['dead_button']] if MV.dead_button(art, code) else [])


def video_outcome(art, backgrounds=()) -> dict | None:
    """What the video step of this build gave: {planned, received, failed: [{clip, reason}], not_asked: [{clip, reason}]}, counted from what the game holds. None when the build asked for no video."""
    video = (getattr(art, 'report', None) or {}).get('video')
    if not video:
        return None
    genre = video.get('genre') or ('fight' if art.roster else 'action')
    kinds = {r['role']: r.get('kind') for r in art.report.get('roles') or ()} | ({'hero': 'hero'} if art.hero else {})
    planned = [(role, m, m in art.motions.get(role, {})) for role in sorted(R.pictured(art)) for m in MV.wanted(art.report, role, kinds.get(role), genre)]
    planned += [('stage', n, n in art.live) for n, what in enumerate(backgrounds or ()) if what and n < len(art.stages)]
    why = {(x.get('role', 'stage'), x.get('motion', x.get('stage'))): (str(x.get('reason')), x.get('asked', True)) for x in (*art.report.get('motions_failed', ()), *art.report.get('live_failed', ()))}
    left = {(x.get('role', 'stage'), x.get('motion', x.get('stage'))): str(x.get('reason') or video.get('not_asked_reason')) for x in video.get('not_asked') or ()}
    unbought = video.get('backgrounds_not_asked') or {}          # no provider of a moving background: its reason, not 'no reason was recorded'
    left |= {('stage', n): str(unbought.get('reason')) for n in unbought.get('stages') or ()}
    failed, not_asked = [], []
    for role, what, there in planned:
        if there:
            continue
        clip = f'{role} {what}'
        if (role, what) in why:
            reason, asked = why[(role, what)]
        elif (role, None) in why:          # the whole role had no picture to start from
            reason, asked = why[(role, None)]
        elif (role, what) in left:
            reason, asked = left[(role, what)], False
        else:
            reason, asked = str(video.get('error') or video.get('blocked') or 'no reason was recorded'), False
        (failed if asked else not_asked).append({'clip': clip, 'reason': reason[:200]})
    return {'planned': len(planned), 'received': sum(there for *_, there in planned), 'failed': failed, 'not_asked': not_asked}


def outcome_sentence(outcome) -> str:
    """The technical line of an outcome with something missing; '' when nothing is."""
    if not outcome or outcome['received'] == outcome['planned']:
        return ''
    parts = [f"{word}: " + '; '.join(f"{x['clip']}: {x['reason'][:120]}" for x in outcome[key][:12]) + (f' (+{len(outcome[key]) - 12} more)' if len(outcome[key]) > 12 else '')
             for key, word in (('failed', 'failed'), ('not_asked', 'not asked')) if outcome[key]]
    return f"VIDEO OUTCOME: {outcome['received']} of {outcome['planned']} videos are in the game. " + '. '.join(parts) + '.'


VIDEO_LIVE = {'he': 'סרטוני תנועה: {received} מתוך {planned} נמצאים במשחק. {failed} נכשלו, {not_asked} לא התבקשו.',
              'en': 'Motion videos: {received} of {planned} are in the game. {failed} failed, {not_asked} were not asked.',
              'ar': 'مقاطع الحركة: {received} من {planned} في اللعبة. فشل {failed}، ولم يُطلب {not_asked}.'}


# the build-level sentence of a Venice trial without its key: first in the live note (its language) and in the build summary (English)
NO_CHARACTER_KEY = {'he': 'אין סרטוני דמויות: חסר VENICE_API_KEY1.', 'en': 'no character video: VENICE_API_KEY1 is missing.',
                    'ar': 'لا مقاطع فيديو للشخصيات: VENICE_API_KEY1 مفقود.'}
# the same, when clips paid before (the motion library) are in the game all the same: only new ones are missing
NO_NEW_CHARACTER_KEY = {'he': 'אין סרטוני דמויות חדשים: חסר VENICE_API_KEY1.', 'en': 'no new character video: VENICE_API_KEY1 is missing.',
                        'ar': 'لا مقاطع فيديو جديدة للشخصيات: VENICE_API_KEY1 مفقود.'}


def no_key_line(art, lang: str) -> str:
    return (NO_NEW_CHARACTER_KEY if any(art.motions.values()) else NO_CHARACTER_KEY)[lang]


def video_live_line(outcome, lang: str) -> str:
    return VIDEO_LIVE[lang].format(received=outcome['received'], planned=outcome['planned'], failed=len(outcome['failed']), not_asked=len(outcome['not_asked']))


def unanimated(art) -> list:
    """'role (kind)' of every pictured sprite that no video was planned for because of its kind, when NOT ONE character of the game has a planned video; [] otherwise."""
    video = art.report.get('video')
    if not video:
        return []
    genre = video.get('genre') or ('fight' if art.roster else 'action')
    kinds = {r['role']: r.get('kind') for r in art.report.get('roles') or ()} | ({'hero': 'hero'} if art.hero else {})
    pictured = sorted(R.pictured(art))
    if not pictured or any(MV.wanted(art.report, role, kinds.get(role), genre) for role in pictured):
        return []
    return [f'{role} ({kinds.get(role) or "no kind"})' for role in pictured]


def no_kind(art) -> list:
    """The pictured sprites with no kind on the report: no video is planned for them."""
    if not art.report.get('video'):
        return []
    kinds = {r['role'] for r in art.report.get('roles') or () if r.get('kind')} | ({'hero'} if art.hero else set())
    return sorted(r for r in set(R.pictured(art)) - kinds if not MV.is_alive(art.report, r))          # a living creature has its two clips without a kind


def customer_lines(art, *, lang: str, backgrounds=(), code: str = '', video_off: bool = False) -> list:
    """The lines of this game, in its language; [] when nothing is missing. `backgrounds`: what the game was to have moving in each stage (FreeState.backgrounds_asked)."""
    if art is None:          # a continued game with no generated art: all there is to say is that nothing in it moves by video
        return [LINES[lang]['no_video']] if video_off else []
    still = [LINES[lang]['no_video']] if video_off or (unanimated(art) and not art.live and not videos(art, lang, backgrounds)) else []
    no_key = [no_key_line(art, lang)] if (art.report.get('video') or {}).get('character_key_missing') and videos(art, lang, backgrounds) else []
    return no_key + looks_broken(art, lang, code) + (fighters(art, lang) if art.roster else choosing(art, lang)) + videos(art, lang, backgrounds) + still


# a game of Google's pictures that was delivered with a part of it still drawn by its code (game_free/drawn_return.py)
DRAWN = {'he': {'world': 'חלק מהעולם במשחק (רקע, זירה או מגרש) עדיין מצויר בקוד ולא בתמונה.', 'character': 'יש במשחק דמות שעדיין מצוירת בקוד ולא בתמונה.'},
         'en': {'world': 'A part of the world of the game (a background, an arena or a pitch) is still drawn by code and is not a picture.',
                'character': 'A character of the game is still drawn by code and is not a picture.'},
         'ar': {'world': 'جزء من عالم اللعبة (خلفية أو ساحة أو ملعب) ما زال مرسومًا بالكود وليس صورة.', 'character': 'في اللعبة شخصية ما زالت مرسومة بالكود وليست صورة.'}}


def drawn_lines(kinds, lang: str) -> list:
    return [DRAWN[lang][k] for k in ('world', 'character') if k in kinds]


def size_warnings(measures) -> list:
    """[(kind, the probe's words)] of the hero's size on a phone held sideways, from the measures of the version (game_free/builder._size_warnings writes them)."""
    rows = [m for m in measures.values() if isinstance(m, dict)] if isinstance(measures, dict) else []
    return [(kind, line) for m in rows for line in m.get('layout_warnings') or [] for kind in ('hero_too_small', 'hero_too_big', 'input_locked', 'fighter_under_controls') if str(line).startswith(kind + ':')]


def size_lines(measures, *, lang: str) -> list:
    """The line of a game delivered with a hero outside the recommended size (phone play: the owner's account only); [] otherwise."""
    return list(dict.fromkeys(LINES[lang][kind] for kind, _ in size_warnings(measures)))
