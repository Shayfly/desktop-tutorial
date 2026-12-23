"""What the customer reads in the "ready" message of a game when it has less than was asked. Every sentence is here, in one table, so its wording is changed in one place.

The road: game_free/builder.FreeProbeExecutor puts the lines on the build's behaviour row (customer_lines), the build's status carries them, and assets/app.js (gameLines) writes them under
"ready". A game with nothing missing has no line. No technical word and no reason of a machine: those are in .omni/art.json and in the build's evidence.
Tests: tests/test_game_roster.py. Mutations: tests/negative_controls/game_roster.json."""
from __future__ import annotations

from . import game_roster as R

LINES = {
    'he': {'most': 'ביקשתם {asked} לוחמים. במשחק אחד יש מקום ל-{most} לכל היותר, ולכן יש במשחק {have} לוחמים.',
           'one_gone': 'לוחם אחד לא נכנס למשחק, כי לא התקבלה לו תמונה. אפשר לבחור מבין {have} לוחמים.',
           'gone': '{gone} לוחמים לא נכנסו למשחק, כי לא התקבלו להם תמונות. אפשר לבחור מבין {have} לוחמים.'},
    'en': {'most': 'You asked for {asked} fighters. One game has room for {most} at most, so this game has {have} fighters.',
           'one_gone': 'One fighter is not in the game because no picture of it was received. There are {have} fighters to choose from.',
           'gone': '{gone} fighters are not in the game because no pictures of them were received. There are {have} fighters to choose from.'},
    'ar': {'most': 'طلبتم {asked} مقاتلًا. تتسع اللعبة الواحدة لـ {most} على الأكثر، ولذلك عدد المقاتلين في اللعبة {have}.',
           'one_gone': 'مقاتل واحد غير موجود في اللعبة لأننا لم نحصل على صورة له. عدد المقاتلين المتاحين للاختيار {have}.',
           'gone': 'عدد المقاتلين غير الموجودين في اللعبة {gone}، لأننا لم نحصل على صور لهم. عدد المقاتلين المتاحين للاختيار {have}.'},
}


def fighters(art, lang: str) -> list:
    """When the game has fewer fighters than was asked: more than a game can hold, or a picture that did not come. [] when nothing is missing."""
    words, seen = LINES[lang], R.on_screen(art.report.get('roles'), R.pictured(art))
    asked, gone, have = (art.report.get('roster_choice') or {}).get('fighters'), len(seen.get('roster_gone', [])), len(seen['roster'])
    out = [words['most'].format(asked=asked, most=R.ROSTER_MAX, have=have)] if asked is not None and asked > R.ROSTER_MAX else []
    return out + ([words['one_gone' if gone == 1 else 'gone'].format(gone=gone, have=have)] if gone else [])


def customer_lines(art, *, lang: str) -> list:
    """The lines of this game, in its language; [] when nothing is missing."""
    return fighters(art, lang) if art.roster else []
