// Tiny tones for what happened (game plan G0; G2 replaces them with synthesized sound). Only after a gesture, never
// fatal: a browser without audio turns this layer off and the game plays on. It reads DEF.sound and never writes it.
var audio = null, soundOn = !!DEF.sound, played = 0;
var TONES = { start: [660, 0.08], jump: [520, 0.05], fire: [760, 0.03], hit: [180, 0.12], miss: [200, 0.06],
              win: [880, 0.25], lose: [220, 0.25] };
var SCORE_TONES = { coin: [990, 0.05], stomp: [330, 0.08], kill: [300, 0.05] };
function tone(freq, dur) {
  if (!soundOn) return;
  try {
    if (!audio) audio = new (window.AudioContext || window.webkitAudioContext)();
    var o = audio.createOscillator(), g = audio.createGain();
    o.frequency.value = freq; o.type = 'square'; g.gain.value = 0.04;
    o.connect(g); g.connect(audio.destination); o.start(); o.stop(audio.currentTime + dur); played += 1;
  } catch (e) { soundOn = false; }
}
addLayer({
  name: 'sound',
  event: function (ev) {
    var t = TONES[ev.type];
    if (ev.type === 'score') t = ev.data.reason === 'chain' ? [600 + ev.data.chain * 120, 0.06] : SCORE_TONES[ev.data.reason];
    if (t) tone(t[0], t[1]);
  },
  info: function () { return { on: soundOn, played: played }; }
});
