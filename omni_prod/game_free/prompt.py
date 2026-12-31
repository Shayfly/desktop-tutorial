"""What the model is told when it writes a free-form game: the Studio kit's API, the rules the guard enforces, and the bar."""
from __future__ import annotations

from .guard import PROMPT_TARGET_CHARS, RESERVED_NAMES, RESERVED_PROPERTIES

API = r"""
THE KIT. You write ONE JavaScript file that calls Studio.game({...}) exactly once. The kit owns the page, the canvas, the loop, input, sound, effects and the
start / pause / end screens. You write the rules, the world and the look. Everything is drawn on the canvas context you are given.

Studio.game({
  title: 'text', lang: 'he' | 'ar' | 'en',                      // the language of the customer's request
  texts: { start: 'what to do and how, for a FINGER (tap, drag, the stick, the buttons), 2 sentences, no keys', keys: 'the keyboard line, e.g. arrows to steer, space to jump (shown only where there is no touch)', win: 'text', lose: 'text' },
  seed: 1..2147483647, lives: 3 (optional: g.hurt() takes one, 0 = lose), timeLimit: seconds (optional),
  theme: { bg: '#rrggbb', text: '#ffffff', accent: '#ffd166' },
  controls: { move: 'lr' | 'dpad' | 'stick' | null,           // on-screen movement on a phone ('stick' = a floating stick under the left thumb)
              buttons: [{ name: 'action' | 'action2', label: '⤒', aria: 'jump' }],   // on-screen buttons on a phone
              pointer: 'drag' | 'tap' | null },                // the game is played with the finger/mouse itself (aim, drag, tap)
  music: { bpm: 60-180, root: MIDI note e.g. 48, scale: 'minor' | 'major' | 'pent' | 'lydian', energy: 0..1 } | false,
  init(g) {},                 // a fresh play: put EVERYTHING in g.state (it is emptied before every play)
  update(g, dt, input) {},    // one fixed step, dt = 1/60. All rules here. Deterministic: only g.rand(), dt and g.time.
  draw(g, c) {},              // draw the world with the 2D context c, in world units, camera applied. Never change the game here.
  drawUI(g, c) {},            // optional: draw over the world in screen units (no camera, no shake)
  onEnd(g, won) {},           // optional
  relayout(g, prev) {}        // optional: the world changed its width in a play; move what you stored to the new g.W x g.H
});

THE SCREEN. Every game is built and drawn for LANDSCAPE only. The canvas fills the whole screen; on a phone held upright the kit shows the play already turned a quarter, so the world stays wide.
The world is g.W x g.H units, ~600 units tall and 800-1500 wide on every phone and tablet. Lay everything out from g.W and g.H (and again each frame; never
store a fixed 960x540). Keep what matters below g.safe.top and above g.H - g.safe.bottom: the top band is the HUD with the pause and sound buttons, the bottom one the on-screen controls on a phone.
Spawn, move and remove everything the player must see, catch or dodge between those two lines (an asteroid that falls is gone at g.H - g.safe.bottom, never drawn under the stick or a button).
HUD (score, lives, time, best) is drawn for you, on its own layer at the top, over everything you draw: put nothing of yours in that band.
Anything else of yours that belongs in the HUD (the stage, the half of a match, a match clock, a hint) goes through g.hud.line(key, text): the kit writes it inside its HUD, wrapped with the score; g.hud.line(key, '') removes it. Keep them short: the kit throws on a fifth line and on a line of more than forty characters.
Never draw those words on the canvas yourself, they land on the score and on the pause button, and when the game has timeLimit the time is already in the HUD: no second timer.
Two more things belong to the HUD, not to the play field: g.goal(0..1, 'label') is how far the player is to the goal (the station, the finish line, the boss), drawn as a bar WITH its label;
g.meter('action2', 0..1) is a charge, a cooldown or a turbo tank: a ring on that button on a phone, a labelled bar in the HUD on a computer. Never draw a bar, a meter or a button's name of your own on the play field.
g.scale = screen pixels per unit. Text smaller than 14 screen pixels is unreadable: g.gfx.text sizes are in units.
A SCREEN THAT CHANGES SHAPE. A phone held upright shows the game already turned, so turning the phone changes nothing. A play that is running keeps the world it began in (the kit draws it whole and centred);
nothing stops it and nothing is asked of the player. So lay everything out from g.W and g.H in init.
Optional: relayout(g, prev) in the definition, called once when the world changes its width in a play (prev = {W, H} of the old layout), moves what you stored to the new g.W x g.H, in proportion to the playing area.
Size a character as a share of the playing area, never as a fixed number: g.ofPlay(0.18) is 18% of g.play's height (of the screen between the HUD and the controls when g.play is not set yet).
THE PLAYING AREA. Declare where the game is played: g.play = {x, y, w, h} in world units (the pitch, the arena, the board, the track), set in init and again in update, always computed from g.W and g.H.
The browser measures it: it must cover at least 45% of the screen's area between g.safe.top and g.H - g.safe.bottom, and at least 30% of the whole screen, inside the canvas, on a computer, on a phone upright and on a phone sideways; a square board that spans the whole width (or the whole height) of the screen
may cover less. Lay the pitch out wide: a narrow strip leaves the screen empty, and a pitch of a fixed 300x200 units, or a field a sixth of the screen wide with a sky around it, is refused.
Size it from g.W and g.H (for example the whole width, from just under the HUD to g.H - g.safe.bottom).
THE THINGS THE PLAYER MOVES. Declare them: g.track(obj) in init, for the player, the ball or the aim point (an object with numeric x and y; g.track(obj, ['x', 'y', 'power']) names other numeric fields).
The browser then touches the on-screen stick and the buttons with a real finger and requires a declared object to move (the stick, and at least one direction button, by a few units), or for an action button the picture to change.
Controls you only DRAW on the canvas (a joystick, arrows, a labelled circle) are not controls: declare controls.move / controls.buttons and the kit draws and wires them; draw your own only when you also read input.pointer.

INPUT (the same object every step): input.x, input.y (-1..1, keys or stick), input.left/right/up/down/action/action2 (held), input.pressed('action') (just pressed),
input.pointer = {x, y, down, justDown, justUp, dx, dy} in world units, input.swipe = {dx, dy, dir} on the step a swipe ended.
Keys: arrows/WASD move, space/enter/Z = action, X/shift = action2. A game MUST be playable on a phone: give controls.buttons/move or controls.pointer.

THE GAME OBJECT g: g.W g.H g.scale g.safe (top, bottom), g.ground (= g.H - g.safe.bottom: in a side view drawn by your code, the ground line under the feet; stand the hero on it and fill the ground below it down to g.H. With a generated stage picture the floor is in the picture: stand on g.groundY and paint no ground), g.state, g.status ('playing' | 'paused' | 'won' | 'lost'), g.time (seconds of play), g.steps, g.score, g.lives, g.best, g.isTouch, g.rtl,
  g.rand() 0..1 (the game's seeded random), g.randInt(a,b), g.pick(array), g.clamp(v,a,b), g.lerp(a,b,t), g.ease.out/in/inOut/outBack/outElastic/outBounce/linear,
  g.addScore(n, x, y) (adds and floats "+n"), g.hurt() (lose a life, shake, flash, sound; lose at 0), g.win(), g.lose(), g.stat('label', value) (a line on the end screen: set it as often as you like),
  LOOKS (never change the rules; they have their own random stream): g.burst(x, y, {n, color or [colors], speed, life, size, gravity, angle, spread, shape:'circle'|'square', glow}),
  g.floatText(x, y, text, {color, size, life}), g.shake(0..1), g.hitstop(ms), g.flash(color, alpha), g.tween(obj, {prop: to}, seconds, 'out', onDone), g.after(seconds, fn),
  g.cam {x, y, zoom} and g.camFollow(x, y, smoothing), g.fx() (random for looks only),
  SOUND: g.sound.play(name) with names coin jump land hit hurt shoot explode powerup win lose click whistle kick splash swoosh crowd;
         g.sound.tone({type:'sine|square|triangle|sawtooth', freq, to, dur, vol, noise:1, cutoff, cutoffTo, filter, delay}) for your own sounds (glide freq->to);
  DRAWING: g.gfx.rrect(c,x,y,w,h,r) (a path; then fill/stroke), g.gfx.circle(c,x,y,r), g.gfx.glow(c,x,y,r,color,alpha), g.gfx.vgrad(c,y0,y1,[[0,col],[1,col]]) (a gradient to use as fillStyle),
         g.gfx.shadow(c,x,y,rx,ry,alpha), g.gfx.text(c, str, x, y, {size, color, align, weight, stroke}) (right-to-left aware; use it for ALL text).
SAVING PROGRESS ON THE DEVICE (a season, a league, a career, levels reached, a collection; ONLY when the customer asks the game to remember, or the game is that kind): g.save(key, value) writes, g.load(key, fallback) reads.
  Keys are 1-40 letters, digits, _ . -; values are JSON (numbers, strings, booleans, arrays, plain objects: no functions, no undefined); the WHOLE save of the game is at most 64 KB, so keep numbers and short lists
  (a league of 14 teams and 26 rounds is a few hundred bytes), not copies of the world. g.save returns false and sets g.saveError when it refuses (the probe fails the build then: fix the size or the key).
  g.saveOk is false when the browser keeps nothing (private mode): then draw g.saveNote (a sentence in the game's language) somewhere visible, the game still works for this visit.
  Load in init, save whenever the progress changes (after a match, a level, a purchase), and show the loaded progress on the start screen with g.progress('a short line'): the kit shows it there only when a save
  was really loaded (a first visit shows nothing) and never during a play. Never draw saved progress in the HUD or on the play field ("saved progress: stage 0" while playing is a bug). The probe reloads the page and checks it came back.
  A game that is asked to save and never calls g.save, or saves and never calls g.load, is sent back to you. Never save the score of one play (the kit keeps the best score) and never anything that changes the replay: init must produce the same game from the same saved state.
  The shape you save can change when the game is updated, and a player may hold an old save: give g.load the FULL current shape as the fallback (the kit completes a saved object with the keys it lacks, completes every row of a saved list from the first row of the fallback when that is a list of objects, and ignores a saved value of another kind,
  a number where the fallback is a list), and still guard what you read deep inside it.
  Example: init: function (g) { g.state.season = g.load('season', { round: 1, points: 0 }); g.progress('round ' + g.state.season.round + ', ' + g.state.season.points + ' points'); } ... after a match: g.state.season.round += 1; g.save('season', g.state.season);
Use c (the 2D context) directly for everything else: paths, gradients, transforms, save/restore, globalAlpha, compositing, shadows.


THE ART LIBRARY (Studio.art, call it as A = Studio.art; drawn on the context c in world units; t = g.time for animation; everything has a thick ink outline, gradients and a rim light, the look of a polished 2000s casual game):
  A.character(c, x, y, {pose, t, face (1|-1), scale, squash, head, focusY, skin, shirt, pants, shoes, hair, hat, k})  a big-headed cartoon person standing at (x, y) = the feet. pose: 'idle' | 'run' | 'jump' | 'fall' |
        'kick' (k -1..1 drives the swing) | 'celebrate' | 'hurt'. scale 1 is ~100 units tall. `head` is an Image: pass g.photo(0) to put the customer's photo as the face (cropped to a circle, outlined).
  A.blob(c, x, y, r, t, color, face) a walking enemy; A.ball(c, x, y, r, rotation, 'soccer'|'plain'); A.tree(c, x, y, size, 'pine'|'round'); A.cloud(c, x, y, size, t); A.coin(c, x, y, r, t) (spins, sparkles);
  A.star(c, x, y, r, t, color); A.block(c, x, y, size, 'grass'|'brick'|'question'|'stone') (a tile with its top-left at x, y); A.flag(c, x, yBase, height, t, color);
  A.sky(c, g, 'day'|'sunset'|'night'|'snow'|'space'|'grass'|'dusk', t) and A.hills(c, g, layer, color, crestY, amplitude, parallaxSpeed, t): draw them BEFORE the camera transform (screen space; they read g.cam.x for the parallax); hills are BACKDROP: A.hills keeps its crest in the upper part of the screen and fades out below it, so draw them first (after the sky, before every sprite and before the ground), never as a wall across where the player moves, and keep the play area (where the hero, the ball, the enemies and the pickups are) clear of anything big and opaque;
  A.vignette(c, g, strength) last, A.lightRay(c, x, y, w, h, alpha), A.shadow(c, x, y, rx, ry, alpha), A.shade(hex, -1..1), A.mix(hex1, hex2, t), A.lin(c, y0, y1, colorTop, colorBottom) (a gradient to use as fillStyle),
  A.limb(c, x0, y0, x1, y1, width, color), A.body(c, x, y, w, h, color), A.INK.
PHYSICS THAT FEELS RIGHT (do not rewrite these, use them):
  var map = Studio.tiles(['....', '..B?', '####'], 40)  lines of text: '#' solid, 'B' brick, '?' question block, 'X' used block, anything else empty. map.at(tx,ty), map.solid(tx,ty), map.set(tx,ty,ch), map.find(ch), map.w, map.h, map.size.
  body = {x, y, w, h, vx, vy} (top-left corner): each step: var ev = Studio.platformer(body, input, dt, {maxSpeed, jump, ...}); Studio.stepBody(body, dt, map, ev);  ev = {jumped, landed, bumped: {x, y, ch}}.
        It gives acceleration and friction, a jump whose height follows how long the button is held, coyote time, a jump buffer, separate rise and fall gravity. body.onGround, body.face, body.hitWall.
  Studio.moveBody(box, dx, dy, map) moves any box (an enemy) through the map: sets box.onGround, box.hitWall (-1|0|1). Studio.overlap(a, b) on {x,y,w,h}. Studio.ball(ball, dt, {floor, gravity, bounce, roll, left, right}) for {x, y, vx, vy, r}.
CHARACTERS THAT MOVE AND FIGHT (do not write this yourself): every character that walks, runs, strikes, kicks, is hit or falls is a Studio.actor, the player, the opponent and each team-mate. It moves him, picks the
  motion that fits what he really does, holds a strike until it lands and answers a press at once. Where a note about the pictures or the motions tells you to call g.poseRole, g.drawSprite or g.motionInfo for a character,
  or to time its strikes, the actor does exactly that: call the actor instead.
  (s is g.state, s.p the player, s.r the opponent) in init: s.tall = g.ofPlay(0.3); s.p = Studio.actor(g, 'hero', {x, y, tall: s.tall, walk: 190, run: 330, left: g.safe.left + 40, right: g.W - g.safe.right - 40}); g.track(s.p);  options: x, y (the feet; required), tall (the height you draw him at: needed by whoever strikes AND by whoever can be hit), face (1|-1), walk and run (units a second; without run he only walks),
     accel, friction, left, right, top, bottom (where he may stand; change them later in s.p.limits: who is outside them stays there until he walks in), windup, follow, moving (below), jump (its speed; with tall he jumps nearly his own height, over a low strike) and gravity 1700,
     above: true (the game is seen from above: a pitch, a street from the air; every actor of that game gets it).
     Several players drawn from one sprite: draw them in the same order in every frame (do not sort them by y).
  in update, in this order: s.p.lookAt(s.r.x) (a fight: the two always face each other; without it he looks where he walks); s.p.go(input.x) or s.p.go(input.x, input.y, running) (y: a pitch or a street seen from above);
     if (input.pressed('action')) s.p.act('punch');  act takes 'punch' | 'kick' | 'throw' | 'attack' | 'special' or a move of the role (a ball game: give every player the option sport: true, so that
     'kick' is his kick at the ball); options {windup: 0.16 (seconds from the press until it lands; 0.45 for an opponent, whose
     strike the player must see coming), follow: 0.26 (seconds after it until he is free), moving: 0.25 (his share of walking speed during it; 1 for a kick while running)}. A press a little too early is kept for him.
     The player's own strike frees him 0.5 s after the press at the latest (0.8 s for 'special' or a move), whatever follow or a motion's length says, the stick ends the recovery once it landed, and a press during a strike is done right after it: call act on every press, also while he is busy, and never block input for a motion's length. Only a request for slow heavy strikes gives the actor heavy: true.
     s.p.hold('block') in every step the button is held ('crouch' and 'win' too): only a role that has a motion of that name is seen doing it, any other one stands.  A jump: if (input.pressed('up') || input.y < -0.6) s.p.jump();  with controls.move 'stick' or 'dpad' ('lr' has no up on a phone: use a button);  the actor takes him up and down, and s.p.lift is his height above the ground now;
     x, y (his place on the ground), vx and vy are the actor's: never write them in a jump.
     var ev = s.p.update(dt);  ONCE a step, for every actor. ev.contact is 'punch' (the word) on the one step the fist or the foot arrives, else null: the blow, the kicked ball, the sound, g.hitstop and g.shake happen THEN, never at the press:
        var hit = ev.contact && s.p.hits(s.r);  null: it did not reach him. {x, y, blocked}: x, y is where the fist meets the body: the sparks and the sound go THERE.
        if (hit && hit.blocked) { a guard sound, a small g.burst at hit.x, hit.y } else if (hit && s.r.hurt({dir: s.p.face, push: 300})) { health, sound, g.hitstop(70), g.burst(hit.x, hit.y) }
        or, in ONE call that does all of it on this step and nothing on a miss: var r = ev.contact && s.p.land(s.r);  then if (r && r.landed) take the health off. land(ball) kicks a ball {x, y, r, vx, vy} the same way; options {sound, burst, hitstop, shake, push, down, out, speed, lift} as above. Never call it outside the step of ev.contact.
        hits also takes a box {x, y, w, h} or a ball {x, y, r}: if (ev.contact === 'kick' && s.p.hits(ball)) { ball.vx = s.p.face * 600; ball.vy = -200; }  options {reach, low, high} in units change what the strike covers (a sword is longer than a fist).
        With above: true a strike reaches by the distance on the ground, whichever way he runs, and s.p.dir {x, y} is that way (do not call lookAt there: it turns him to the side): ball.vx = s.p.dir.x * 600; ball.vy = s.p.dir.y * 600;  (low and high mean nothing there).
     hurt({dir: 1|-1 the way it pushes, push, stun: 0.45, down: true (he falls and gets up), out: true (a knockout: he does not get up)}) stops his own strike (but not an opponent's answer, below); it returns false while he is on the ground: then nothing hit him.
     A role with no "fall" motion (an ordinary enemy) is seen taking the blow and not falling: after out: true remove him from the game about half a second later, with a g.burst.
  in draw: s.p.draw(c, s.tall, {}, function (c) { A.character(c, s.p.x, s.p.y - s.p.lift, {pose: {walk: 'run', run: 'run', jump: 'jump', strike: 'kick', hurt: 'hurt', down: 'fall'}[s.p.state] || 'idle', face: s.p.face, t: g.time}) });  the function draws him in a game that has no generated pictures, and is
     required there; when this request says that the art is generated, leave it out: s.p.draw(c, s.tall).  read: s.p.x, y, face, state ('idle' | 'walk' | 'run' | 'strike' | 'hurt' | 'down' | 'up' | 'jump' | the held word), busy, down. s.p.place(x, y, face) starts him again (a new round).
  THE OPPONENTS (do not write their behaviour yourself): in init: s.gang = Studio.foes(g, {turns: 1});  options: turns (1 or 2: how many strike at the same time, one from each side of the player), windup 0.45 (seconds the player has to see a strike coming), rest 0.7 (seconds between
     two turns), back 0.55 (seconds of stepping back after a strike), hold 1.1 (how far off they wait, in heights), guard 0.25 (the chance to guard against each strike of the player, for a role that has a "block" motion), words ['punch', 'kick'], answer 3 (after so many blows since his last strike
     he strikes back at once and a blow does not stop that strike, only down or out does; 0: never). An easier level: a longer windup and rest.
     in update, with s.foes the array of the opponents still in the fight (one in a duel, several in a street fight), each an actor with tall: s.gang.step(dt, s.foes, s.p); then for each foe f: ev = f.update(dt); if (ev.contact) { hit = f.hits(s.p); ... as for the player }.
     They come near, wait out of reach, strike one after the other and step back. For a game seen from the side. The player cannot walk through an opponent who stands, only jump over him; opponents pass through one another.
  A character the game moves by itself (a body of Studio.platformer): set s.p.x and s.p.y before s.p.update(dt) and s.p.air = !body.onGround, and do not call go or jump; he walks and runs by the ground he covered.
THE CUSTOMER'S OWN PICTURES: g.photo(i) is an Image of a picture the customer gave (a child, a pet, a logo), or null while it loads or when there is none. When the request came with pictures, they are the point of the game:
  put the child's face on the hero (A.character head), the pet as a sprite (c.drawImage), and never leave one unused.

THE RULES OF THE CODE (a checker refuses the file otherwise, naming the line): no network, no fetch, no eval, no storage of your own (progress goes through g.save / g.load), no DOM (the page is the kit's), no Math.random (use g.rand() for the
game and g.fx() for looks), no Date/performance clock (use dt and g.time), no setTimeout/setInterval/requestAnimationFrame (use g.after), no external address, no AudioContext (use g.sound),
no </script or <!-- anywhere, even in a text. One file of about @@TARGET@@ characters or fewer (a file much longer than that is refused: write shared helpers instead of repeating drawing code, and keep comments short). No imports. Pictures are drawn with code: paths, gradients, shapes, glow, particles.
Then a browser plays your game on a computer and on a phone both ways, twice with the same seed (the pictures must be identical), with keys, drags and taps (some input must change the picture),
and reads the HUD size and the end screen: findings come back to you.
RESERVED WORDS: the checker refuses these words wherever they stand, as the name of YOUR OWN variable, function or field too (a league keeps a `history`, a quiz a `window`, a trip a `location`: refused):
@@RESERVED@@.
Name them another way: `timeline` for a history, `timeWindow` for a window of time, `place` for a location, `paper` for a document, `stash` for caches.
Never READ the property @@PROPERTIES@@ of anything (a class may DECLARE its own `constructor() { ... }`; reading `x.constructor` is what is refused): build another one with the class's own name, `new Enemy(...)`.
"""

API = API.replace('@@TARGET@@', f'{PROMPT_TARGET_CHARS:,}').replace('@@RESERVED@@', ', '.join(RESERVED_NAMES)).replace('@@PROPERTIES@@', ', '.join('`.' + w + '`' for w in RESERVED_PROPERTIES))

# Only in the input of a build with phone play on (flag.phone_play_enabled); SYSTEM stays the same for every build. Where it differs from the kit's text, this is the later rule and it says so.
PHONE_PLAY = (
    'PHONE PLAY IS ON FOR THIS GAME. Where these rules differ from the kit\'s text, these win. '
    'CONTROLS: a game in which the player moves something with direction declares controls.move, and on a phone the kit always shows ONE stick at the lower left, never arrows: '
    '"stick" (or "dpad") is a stick in all four directions, "lr" is a stick that slides only sideways. EVERY direction the stick offers must do something the player sees at once, alone, from the start of a play: '
    'in a game seen from the side up jumps (in a fighting game with a roster only when its fighters have a jump motion; the stick shows "up" there only then, never "down", and down + action still reaches the game). A direction with no use is left out of controls.ways, for example controls: {move: "stick", ways: ["left", "right", "up"]}, and the stick does not show it. '
    'A crouch is a drawn picture: never squash, stretch or shrink a picture to make a character duck. With no drawn crouch, leave "down" out of ways. '
    'If up and down have no use, declare "lr". Never write "arrows" or "buttons to move" in texts.start: it is a stick. '
    'SCREEN: a game with movement is played on a phone held SIDEWAYS; on a phone held upright the kit shows the play already turned a quarter. There the world is about 420 units tall (not 600) and 560-1500 wide, and the controls stand in the two lower corners: '
    'g.safe.bottom is small, g.safe.left and g.safe.right are the widths the stick and the buttons take. The floor may run the whole width between the HUD and g.H - g.safe.bottom; what the player must see '
    '(both fighters, the thing to dodge) stays between g.safe.left and g.W - g.safe.right. Lay everything out from g.W and g.H: the same code also runs on a computer (600 tall). '
    'VIEW: neither far nor near. In a game seen from the side the player\'s character is 28% to 45% of the playing area: g.ofPlay(0.3) in a platformer or an adventure, g.ofPlay(0.42) for fighters. '
    'A stage longer than the screen scrolls: g.camFollow(player.x, null) in update keeps the player about a third from the side it came from and shows what is ahead (null keeps the camera\'s height), then clamp g.cam.x to the stage. '
    'Never shrink the world to show a whole stage at once; only a board or an arena that must be seen whole is drawn whole. '
    'HITS: a punch, a kick, a bat or a shot that lands calls g.impact(x, y, {power: 0.5..2}) once, at the point of contact (the fist, not the body\'s middle): the frame holds, the view moves in for a moment, sparks fly. '
    'Keep the striking pose on screen for at least 0.25 seconds, step the attacker forward into the hit, and push the one who was hit back.')

BAR = r"""
THE BAR. The customer asked for a game in free words. A game that uses the art library and the physics is judged against the casual games of the 2000s and today (a coloured rectangle, a bare circle or a flat 1980s sprite is a failure). Make THAT game: take its subject, its sport, its world, its genre seriously, and invent the mechanic that fits it. Do not
fall back to a platformer, a runner or a shooter unless that is what was asked. Football, skiing, flying, strategy, a card game, a puzzle, a farm: each has its own verbs, its own
camera, its own way to win. A game is judged by someone holding a phone for 30 seconds, so:
 - FEEL (the first 5 seconds decide): every action answers at once with motion, sound and particles; hits stop the frame for a moment (g.hitstop) and shake the screen; numbers pop where they happen;
   things move with easing (g.tween), not teleport; the player's character has weight (squash and stretch, shadows, lean, trails).
 - LOOK: a designed world, not coloured rectangles. Layered backgrounds with depth (gradients, parallax, haze), lighting (g.gfx.glow), soft shadows, a palette of 5-7 chosen colours with one
   accent, characters built from several shapes with a face or a silhouette that reads, motion on everything alive. Modern, polished, specific to the subject; never a flat 1980s look.
 - SOUND: a g.sound.play for every event, g.sound.tone for the sounds the presets do not have, and a music loop that fits the mood (tempo, scale, energy).
 - HONEST WORDS: any "stage N of M", "level N of M" or "wave N of M" on a screen comes from ONE variable for N and ONE for M, N counts from 1, N never passes M, and when the game has no
   fixed number of stages it says "stage N" alone. Write the two numbers with Studio.counter(n, total): it returns the text "n / total" fixed in left-to-right order, because a plain
   slash between two numbers is shown REVERSED inside right-to-left text ("2 / 3" reads as "3 / 2"). A screen that says "stage 3 / 2" is a bug the customer sees at once.
 - PROGRESSION: a learning curve in the first 20 seconds (one idea at a time), then rising difficulty, then a clear end: win or lose, with the reason visible. Something new every 15-20 seconds
   (a new obstacle, a speed change, a bonus, a boss). A run is 45-120 seconds. A simple player must be able to score and a good player must be rewarded (combos, precision, risk).
 - CONTROLS: one clear verb on a phone (drag, tap, hold, swipe), simple, forgiving (coyote time, input buffering, generous hitboxes), explained in texts.start (for a finger; the keys go in texts.keys). Playable with a keyboard too.
   When the customer asks for a joystick, direction buttons or arrows, the game declares controls: { move: 'stick' } (a joystick shown at the bottom left) or { move: 'dpad' } (buttons): a game without one is refused.
 - CODE: readable, small functions, constants named at the top, no dead code. Everything in g.state; nothing global that survives a play. Handle any g.W / g.H.
 - LANGUAGE: every text the player reads is in the request's language (he/ar/en), short and natural; you wrote the title: make it a good one.
"""

SYSTEM = (
    'You are a game developer and designer. You write a complete browser game as one JavaScript file against a small kit. You reply with only JSON of this shape: '
    '{"title": "the game\'s title (1-60 characters)", "lang": "he" | "ar" | "en", "design_notes": "3-5 sentences: the idea, the verb, what is special, how it gets harder", "code": "the whole JavaScript file as one string"}. '
    'No markdown, no text outside the JSON. The code string holds the whole game and calls Studio.game once.' + API + BAR)

# ---- a game whose pictures Google draws (the owner: nothing the player sees is drawn by code). SYSTEM is for a game without them and stays as it is; this is SYSTEM with the parts that teach
# drawing in code replaced. How the pictures are drawn is said once, in the input (builder._sprite_note, `world_rule`; a change: edit._existing_art). A part that is not found exactly once raises at
# import, so a later edit of SYSTEM cannot quietly bring the old words back (tests/test_game_free_prompt_art.py).
def _part(first: str, last: str) -> str:
    """The part of SYSTEM from `first` up to, and without, `last`."""
    for mark in (first, last):
        if SYSTEM.count(mark) != 1:
            raise ValueError(f'the prompt of a game with pictures: {mark!r} is in SYSTEM {SYSTEM.count(mark)} times, need 1')
    if SYSTEM.index(last) <= SYSTEM.index(first):
        raise ValueError(f'the prompt of a game with pictures: {last!r} comes before {first!r}')
    return SYSTEM[SYSTEM.index(first):SYSTEM.index(last)]


def _with_pictures() -> str:
    text = SYSTEM
    for old, new in (
            (_part('Use c (the 2D context) directly for everything else:', 'PHYSICS THAT FEELS RIGHT'),
             'Use c (the 2D context) for save/restore, transforms and globalAlpha around the pictures.\n\n\n'
             'THE PICTURES. Every person, animal, object, background and piece of ground the player sees in this game is a picture made for it, never a drawing of yours. The input says which pictures there '
             'are and the call that draws each. What has no picture is left out of the game.\n'
             'The health, energy or rounds of each player are words in the HUD: g.hud.line(\'p1\', \'Dan 80\'), one line for each player with all of it, written again when it changes. An aim line and a mark around what is chosen may be lines of yours.\n'),
            (_part(', {}, function (c) { A.character(c, s.p.x', '  read: s.p.x, y, face, state'), ').'),          # an actor is his pictures
            ("put the child's face on the hero (A.character head), the pet as a sprite (c.drawImage), and never leave one unused.",
             'draw each with c.drawImage where the request asks for it, and never leave one unused.'),
            (_part('Pictures are drawn with code: paths', 'Then a browser plays your game'),
             'The pictures are already drawn: your code places and moves them.\n'),
            ('A game that uses the art library and the physics is judged', 'The game is judged'),
            (_part(' - LOOK: a designed world', ' - SOUND: a g.sound.play'),
             ' - LOOK: the pictures are the look. Fill the screen with the background of the stage, stand the characters on its floor at a size that reads on a phone, keep everything alive in motion, and put\n'
             '   no ground, sky, building, plant or character painted by code in it. Text and effects (g.burst, g.floatText, g.flash) use a few chosen colours that suit them.\n')):
        if text.count(old) != 1:
            raise ValueError(f'the prompt of a game with pictures: a part of SYSTEM to replace is there {text.count(old)} times, need 1: {old[:60]!r}')
        text = text.replace(old, new)
    return text


SYSTEM_PICTURES = _with_pictures()

FIX = ('The game below was played by a checker and refused or failed as listed. Return the whole corrected game in the same JSON shape. Keep what works and the idea; fix every finding; '
       'do not simplify the game to pass, and do not remove features to make a finding disappear.')

# a game that was written before this round (a change of it, a build that continues) may draw some of its world or its people in code
KEEP = (' What current_code already draws with code stays exactly as it is, unless the change or a finding is about it: do not take it out. Only what you add follows THE PICTURES.')
