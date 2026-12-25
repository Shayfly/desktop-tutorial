"""What the customer reads in the "ready" message of a game when it has less than was asked. Every sentence is here, in one table, so its wording is changed in one place.

The road: game_free/builder.FreeProbeExecutor puts the lines on the build's behaviour row (customer_lines), the build's status carries them, and assets/app.js (gameLines) writes them under
"ready". A game with nothing missing has no line. No technical word and no reason of a machine: those are in .omni/art.json and in the build's evidence.
Tests: tests/test_game_roster.py. Mutations: tests/negative_controls/game_roster.json."""
from __future__ import annotations

from . import game_motion as GM
from . import game_roster as R

LINES = {
    'he': {'most': 'ביקשתם {asked} לוחמים. במשחק אחד יש מקום ל-{most} לכל היותר, ולכן יש במשחק {have} לוחמים.',
           'one_gone': 'לוחם אחד לא נכנס למשחק, כי לא התקבלה לו תמונה. אפשר לבחור מבין {have} לוחמים.',
           'gone': '{gone} לוחמים לא נכנסו למשחק, כי לא התקבלו להם תמונות. אפשר לבחור מבין {have} לוחמים.',
           'no_choosing': 'במשחק הזה אין מסך לבחירת לוחם.',
           'no_videos': 'הדמויות והרקעים במשחק הם תמונות בלי תנועה.',
           'hero_too_small': 'כשהטלפון מוחזק לרוחב, הדמות הראשית קטנה מהמומלץ.', 'hero_too_big': 'כשהטלפון מוחזק לרוחב, הדמות הראשית גדולה מהמומלץ.',
           'one_motion': 'תנועה אחת של דמות חסרה במשחק.', 'motions': '{n} תנועות של דמויות חסרות במשחק.',
           'one_still': 'רקע אחד נשאר תמונה בלי תנועה.', 'stills': '{n} רקעים נשארו תמונות בלי תנועה.'},
    'en': {'most': 'You asked for {asked} fighters. One game has room for {most} at most, so this game has {have} fighters.',
           'one_gone': 'One fighter is not in the game because no picture of it was received. There are {have} fighters to choose from.',
           'gone': '{gone} fighters are not in the game because no pictures of them were received. There are {have} fighters to choose from.',
           'no_choosing': 'This game has no screen to choose a fighter.',
           'no_videos': 'The characters and the backgrounds of the game are pictures without movement.',
           'hero_too_small': 'On a phone held sideways the main character is smaller than recommended.', 'hero_too_big': 'On a phone held sideways the main character is larger than recommended.',
           'one_motion': 'One movement of a character is missing from the game.', 'motions': '{n} movements of characters are missing from the game.',
           'one_still': 'One background stayed a picture without movement.', 'stills': '{n} backgrounds stayed pictures without movement.'},
    'ar': {'most': 'طلبتم {asked} مقاتلًا. تتسع اللعبة الواحدة لـ {most} على الأكثر، ولذلك عدد المقاتلين في اللعبة {have}.',
           'one_gone': 'مقاتل واحد غير موجود في اللعبة لأننا لم نحصل على صورة له. عدد المقاتلين المتاحين للاختيار {have}.',
           'gone': 'عدد المقاتلين غير الموجودين في اللعبة {gone}، لأننا لم نحصل على صور لهم. عدد المقاتلين المتاحين للاختيار {have}.',
           'no_choosing': 'لا توجد في هذه اللعبة شاشة لاختيار مقاتل.',
           'no_videos': 'الشخصيات والخلفيات في اللعبة صور بلا حركة.',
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
    motions = [m in art.motions.get(role, {}) for role in R.pictured(art) for m in GM.motions_for(kinds.get(role), genre)]
    moving = [n in art.live for n, what in enumerate(backgrounds or ()) if what and n < len(art.stages)]
    words, gone, still = LINES[lang], motions.count(False), moving.count(False)
    if gone + still and not any(motions + moving):
        return [words['no_videos']]
    return ([words['one_motion' if gone == 1 else 'motions'].format(n=gone)] if gone else []) + ([words['one_still' if still == 1 else 'stills'].format(n=still)] if still else [])


def customer_lines(art, *, lang: str, backgrounds=()) -> list:
    """The lines of this game, in its language; [] when nothing is missing. `backgrounds`: what the game was to have moving in each stage (FreeState.backgrounds_asked)."""
    return (fighters(art, lang) if art.roster else choosing(art, lang)) + videos(art, lang, backgrounds)


def size_warnings(measures) -> list:
    """[(kind, the probe's words)] of the hero's size on a phone held sideways, from the measures of the version (game_free/builder._size_warnings writes them)."""
    rows = [m for m in measures.values() if isinstance(m, dict)] if isinstance(measures, dict) else []
    return [(kind, line) for m in rows for line in m.get('layout_warnings') or [] for kind in ('hero_too_small', 'hero_too_big') if str(line).startswith(kind + ':')]


def size_lines(measures, *, lang: str) -> list:
    """The line of a game delivered with a hero outside the recommended size (phone play: the owner's account only); [] otherwise."""
    return list(dict.fromkeys(LINES[lang][kind] for kind, _ in size_warnings(measures)))
