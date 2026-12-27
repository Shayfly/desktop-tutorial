"""The motions of a person by the kind of game (the owner 2026-12-27: many motions, organised by genre). One place, data only.

A row: `words` that name the genre in the request, `states` (the base motions a person of such a game gets; only these are bought), `moves` (one-shot moves the game kit
plays today: the model picks some and declares them as the character's own) and `engine` (what such a game would also want and the kit cannot play: never bought).
The kit plays a role's own move once, to its end; only standing, walking and running go round, and only a guard, a crouch and a victory are held."""
from __future__ import annotations

import re

LOOP = 'goes round while the character does it, and a move plays once: only standing, walking and running go round'
HOLD = 'is held for as long as the player holds it, and a move cannot be held: only a guard, a crouch and a victory are'
PAIR = 'two characters in one movement: every clip is of one character'
PLACE = 'the character is on something or in something (a wall, a car, a horse, water): the kit has no such state'

ALL = ('idle', 'walk', 'run', 'strike-a', 'strike-b', 'jump', 'crouch', 'hit', 'fall', 'get-up', 'special', 'block', 'win')
_BALL = ('idle', 'walk', 'run', 'strike-a', 'strike-b', 'jump', 'hit', 'fall', 'get-up', 'win')


def _words(english: str, hebrew: str) -> str:
    """The pattern of a kind's names: a Hebrew one is a whole word (with its attached "and", "the", "in"...), never a piece of another (אימה inside מתאימה)."""
    return english + '|(?<![א-ת])[והבלמשכ]{0,3}(?:' + hebrew + ')(?![א-ת])'


def _row(words: str, states: tuple, moves: str, engine: dict) -> dict:
    return {'words': re.compile(words, re.IGNORECASE), 'states': states, 'moves': dict(line.split(': ', 1) for line in moves.strip().splitlines() if line), 'engine': engine}


# The first row whose words are in the request is the game's: the narrow ones stand before the wide ones.
GENRES = {
    'football': _row(_words(r'\b(?:football|soccer)\b', 'כדורגל(?:ן|נים)?'), _BALL, """
pass: passes the ball a short way with the inside of the foot
longpass: kicks a long high pass with a full swing of the leg
powershot: shoots at the goal as hard as possible
curveshot: shoots with the inside of the foot so the ball curves, the body leaning away
volley: kicks a ball in the air before it lands
header: jumps and heads the ball forward
tackle: slides on the ground with one leg out to take the ball
chest: stops a ball with the chest and lets it drop
throwin: throws the ball in from over the head with both hands
diveleft: dives full length to the left with both hands to stop a ball
diveright: dives full length to the right with both hands to stop a ball
catch: catches a ball with both hands and holds it to the chest
""", {'dribble': LOOP, 'shield': HOLD}),
    'basketball': _row(_words(r'\bbasketball\b', 'כדורסל(?:ן|נים)?'), _BALL, """
pass: pushes a chest pass forward with both hands
bouncepass: passes the ball down so it bounces forward
jumpshot: jumps and shoots the ball with one hand at the top
layup: takes a step up and lays the ball in with one hand
dunk: jumps high and slams the ball down with one hand
blockshot: jumps with one arm stretched up to stop a shot
steal: swipes one hand low and fast to take the ball
rebound: jumps and pulls the ball down with both hands
""", {'dribble': LOOP, 'alleyoop': PAIR}),
    'tennis': _row(_words(r'\btennis\b', 'טניס'), _BALL, """
forehand: swings the racket across the body in a forehand stroke
backhand: swings the racket from the other side in a backhand stroke
serve: tosses the ball up and serves it hard from over the head
smash: jumps and smashes a high ball down
lob: brushes under the ball to lift it high
lunge: lunges wide to the side to reach a far ball
""", {'rally': LOOP}),
    'volleyball': _row(_words(r'\bvolleyball\b', 'כדורעף'), _BALL, """
serve: tosses the ball up and serves it hard over the head
dig: crouches and passes a low ball up with both forearms
set: lifts the ball softly up with the fingers of both hands
spike: jumps high and hits the ball down hard
dive: dives forward to the ground to save a ball
""", {'rotate': PAIR}),
    'boxing': _row(_words(r'\b(?:boxing|boxer|martial arts|karate|kung ?fu|taekwondo|muay thai)\b', 'אגרוף|אגרופים|איגרוף|קראטה|קונג פו|אומנויות לחימה'), ALL, """
jab: snaps a short fast straight punch with the leading hand
cross: throws a hard straight punch with the back hand, the hips turning
hook: swings a short punch round from the side with a bent arm
uppercut: drives a punch upward from below the chin line
lowkick: kicks low at the shin with a fast sweep
roundhouse: swings a high kick round from the side, the body turning
flyingkick: leaps and kicks forward with one leg stretched
sweep: drops low and sweeps a leg along the ground
lighthit: is hit lightly, the head snaps back and it stands again
heavyhit: is hit hard, staggers back two steps and recovers
fallback: is knocked off its feet and falls on its back
fallfront: collapses forward onto its face
""", {'grapple': PAIR, 'throwfoe': PAIR, 'weave': LOOP}),
    'beatemup': _row(_words(r'\bbeat.?em.?up\b|\bbrawler\b', 'מכות ברחוב'), ALL, """
jab: snaps a short fast straight punch
hook: swings a short punch round from the side
uppercut: drives a punch upward from below
elbow: strikes hard with the elbow
knee: drives a knee up into the opponent
flyingkick: leaps and kicks forward with one leg stretched
swing: swings a weapon in a wide arc with both hands
throwitem: throws what is in the hand forward overarm
pickup: bends down and picks something up from the ground
heavyhit: is hit hard, staggers back and recovers
""", {'grapple': PAIR, 'carry': LOOP}),
    'runner': _row(_words(r'\bendless runner\b|\brunner game\b|\binfinite runner\b', 'ריצה אינסופית|משחק ריצה'), ('idle', 'walk', 'run', 'jump', 'crouch', 'hit', 'fall', 'win'), """
roll: rolls forward on the ground and comes up running
slide: slides low on the ground under an obstacle
leap: takes a long high leap over a gap
stumble: trips, stumbles and catches itself
grab: reaches up and grabs something as it passes
""", {'glide': LOOP, 'wallrun': PLACE, 'hang': HOLD}),
    'platformer': _row(_words(r'\bplatformer\b|\bplatform game\b', 'פלטפורמה|פלטפורמות|פלטפורמר'), ('idle', 'walk', 'run', 'strike-a', 'jump', 'crouch', 'hit', 'fall', 'get-up', 'win'), """
doublejump: tucks and flips in the air for a second jump
stomp: drops straight down feet first to crush what is below
dash: bursts forward in one quick dash
throwitem: throws a small thing forward overarm
pickup: bends down and picks something up
""", {'climb': PLACE, 'swim': PLACE, 'glide': LOOP, 'walljump': PLACE}),
    'stealth': _row(_words(r'\bstealth\b', 'התגנבות'), ('idle', 'walk', 'run', 'strike-a', 'crouch', 'hit', 'fall', 'get-up', 'win'), """
takedown: strikes one fast silent blow from behind
peek: leans out to look and pulls back
throwitem: tosses a small thing to make a noise
pickup: crouches and picks something up
hide: drops down small and covers up
""", {'sneak': LOOP, 'crawl': LOOP, 'wallcover': PLACE}),
    'horror': _row(_words(r'\b(?:horror|zombies?)\b', 'אימה|זומבי|זומבים'), ALL, """
swing: swings a heavy object in a wide arc
shoot: raises a weapon and fires one shot, the arms kicking back
reload: reloads the weapon in the hands
bite: lunges forward and bites
claw: rakes forward with both hands
rise: climbs up out of the ground onto its feet
scare: flinches back in fright with the hands up
""", {'shamble': LOOP, 'crawl': LOOP, 'grapple': PAIR}),
    'shooter': _row(_words(r'\bshooter\b|\bshooting game\b|\bfps\b', 'משחק יריות'), ('idle', 'walk', 'run', 'jump', 'crouch', 'hit', 'fall', 'get-up', 'win'), """
shoot: raises the weapon and fires one shot, the arms kicking back
burst: fires a short burst, the body shaking with it
reload: reloads the weapon in the hands
grenade: throws a grenade far overarm
melee: strikes forward with the weapon
roll: rolls sideways on the ground and comes up
""", {'aim': HOLD, 'strafe': LOOP, 'cover': PLACE}),
    'strategy': _row(_words(r'\b(?:strategy|tower defen[cs]e)\b', 'אסטרטגיה|אסטרטגי'), ('idle', 'walk', 'strike-a', 'hit', 'fall', 'win'), """
shoot: fires one shot forward
cast: raises both hands and casts a spell
build: hammers at something in front of it
gather: bends and gathers something from the ground
heal: raises a hand and sends help to a friend
""", {'march': LOOP, 'ride': PLACE}),
    'rpg': _row(_words(r'\b(?:rpg|adventure|quest)\b', 'הרפתקה|הרפתקאות|הרפתקנות|תפקידים'), ALL, """
slash: slashes a sword across in one stroke
thrust: stabs a weapon straight forward
shoot: draws a bow and looses one arrow
cast: raises both hands and casts a spell
drink: drinks from a bottle
pickup: bends down and picks something up
talk: speaks with one hand moving, then stands again
open: reaches forward and pushes something open
""", {'ride': PLACE, 'swim': PLACE, 'climb': PLACE}),
    'racing': _row(_words(r'\b(?:racing|race car|car race)\b', 'מרוץ|מירוץ|מרוצים|מרוצי|מירוצים|מירוצי'), ('idle', 'walk', 'run', 'hit', 'win'), """
wave: waves one arm high
flag: swings a flag down to start
cheer: jumps and pumps a fist
climbin: bends and steps in through a car door
""", {'drive': PLACE, 'steer': PLACE}),
    'dance': _row(_words(r'\bdanc(?:e|ing)\b', 'ריקוד|ריקודים|לרקוד'), ('idle', 'walk', 'run', 'jump', 'win'), """
spin: spins once all the way round on one foot
wave: rolls a wave through both arms
kickstep: kicks one leg high on the beat
moonwalk: slides back smoothly on its feet
drop: drops to the floor in a split and comes back up
clap: claps over the head on the beat
pose: strikes a big finishing pose
""", {'groove': LOOP, 'partner': PAIR}),
    'action': _row(r'(?!)', ALL, '', {}),          # a game of no named kind: every base motion, and no list of moves
}


# "no zombies", "not a platformer", "בלי זומבים": a negation up to three words before the name, with no punctuation between.
_NOT = re.compile(r"(?:\b(?:no|not|without|never|don'?t|doesn'?t|isn'?t)\b|(?<![א-ת])(?:בלי|ללא|לא|אל|אין)(?![א-ת]))(?:[ \t]+[\w'’-]+){0,3}[ \t]*$", re.IGNORECASE)


def set_of(text) -> str:
    """The row of GENRES the request names without denying it; 'action' when it names none."""
    text = (text or '').replace('’', "'")
    return next((key for key, row in GENRES.items() if any(not _NOT.search(text[:m.start()]) for m in row['words'].finditer(text))), 'action')


def needs_engine(name: str) -> str | None:
    """Why no game plays this move today, or None."""
    return next((row['engine'][name] for row in GENRES.values() if name in row['engine']), None)


def note(key: str | None) -> str:
    """What the model is told about the motions of this kind of game: '' for a game of no named kind."""
    if key in (None, 'action'):
        return ''
    row = GENRES[key]
    return (f' This is a {key} game: of the motions above a person gets only {", ".join(row["states"])} (call no other base state). Pick its own "moves" from these, the ones the game really plays: '
            + '; '.join(f'"{name}" ({what})' for name, what in row['moves'].items()) + '.')
