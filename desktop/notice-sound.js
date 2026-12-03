// The notice's chime, made with Web Audio rather than shipped as a recording. A chime is a few short notes, each
// played by a small instrument (a voice) built from sines: a bell, a marimba bar, a glass, a kalimba tine, an
// electric piano, a wood block, a bubble. A reply that did not finish plays the same chime an octave lower and
// softer, so the two can be told apart without looking.
"use strict";

// [ratio to the note, level, how long it lasts as a share of the note's length]
const VOICES = {
  bell: [[1, 1, 1], [2.01, 0.22, 0.45], [3.02, 0.07, 0.25]],
  marimba: [[1, 1, 1], [3.93, 0.16, 0.12], [9.2, 0.03, 0.05]],
  glass: [[1, 1, 1], [1.003, 0.6, 0.9], [2.76, 0.12, 0.35]],      // two close sines beat: a shimmer
  kalimba: [[1, 1, 1], [5.95, 0.1, 0.1], [2, 0.05, 0.5]],
  epiano: [[1, 1, 1], [2, 0.3, 0.6], [7.02, 0.06, 0.08]],          // the tine's quick high ping
  wood: [[1, 1, 1], [2.7, 0.35, 0.6]],
  bubble: [[1, 1, 1]],
};

// notes: [frequency, start, length, voice]
const n = (f, at, len, voice) => [f, at, len, voice];
const CHIMES = {
  dingdong: { label: "Ding-dong", level: 0.21, notes: [n(1318.51, 0, 0.7, "bell"), n(1046.5, 0.15, 1.1, "bell")] },
  rise: { label: "Rise", level: 0.197, notes: [n(1046.5, 0, 0.55, "bell"), n(1567.98, 0.12, 1, "bell")] },
  marimba: { label: "Marimba", level: 0.218,
    notes: [n(523.25, 0, 0.5, "marimba"), n(659.25, 0.075, 0.5, "marimba"), n(783.99, 0.15, 0.8, "marimba")] },
  glass: { label: "Glass", level: 0.148, notes: [n(1760, 0, 1.2, "glass")] },
  kalimba: { label: "Kalimba", level: 0.222, notes: [n(783.99, 0, 0.6, "kalimba"), n(1174.66, 0.11, 0.9, "kalimba")] },
  chord: { label: "Soft chord", level: 0.09,
    notes: [n(523.25, 0, 1.2, "epiano"), n(659.25, 0.012, 1.2, "epiano"), n(783.99, 0.024, 1.2, "epiano"),
            n(1046.5, 0.036, 1.2, "epiano")] },
  sparkle: { label: "Sparkle", level: 0.189,
    notes: [n(2093, 0, 0.35, "bell"), n(1760, 0.06, 0.35, "bell"), n(1567.98, 0.12, 0.4, "bell"),
            n(1318.51, 0.18, 0.8, "bell")] },
  tock: { label: "Tick-tock", level: 0.191, notes: [n(1244.51, 0, 0.09, "wood"), n(932.33, 0.11, 0.12, "wood")] },
  bubble: { label: "Bubble", level: 0.276, notes: [n(520, 0, 0.13, "bubble"), n(780, 0.1, 0.16, "bubble")] },
  harp: { label: "Harp", level: 0.131,
    notes: [n(587.33, 0, 0.9, "kalimba"), n(739.99, 0.045, 0.9, "kalimba"), n(880, 0.09, 0.9, "kalimba"),
            n(1174.66, 0.135, 1.1, "kalimba")] },
};
const DEFAULT_CHIME = "chord";                       // the one the person chose by ear

function strike(ctx, out, freq, at, length, voice) {
  for (const [ratio, level, fade] of VOICES[voice] || VOICES.bell) {
    const osc = ctx.createOscillator(), gain = ctx.createGain();
    osc.type = "sine";
    const end = at + length * fade;
    if (voice === "bubble") {                          // a bubble's pitch leaps up as it pops
      osc.frequency.setValueAtTime(freq * 0.6, at);
      osc.frequency.exponentialRampToValueAtTime(freq * ratio * 1.5, at + length * 0.6);
    } else osc.frequency.value = freq * ratio;
    gain.gain.setValueAtTime(0.0001, at);
    gain.gain.exponentialRampToValueAtTime(level, at + 0.005);       // struck: no click, no swell
    gain.gain.exponentialRampToValueAtTime(0.0001, end);
    osc.connect(gain).connect(out);
    osc.start(at);
    osc.stop(end + 0.02);
  }
}

// Schedules chime *name* on *ctx* (an AudioContext, or an OfflineAudioContext to render it); returns its length.
function chime(ctx, ok = true, at = ctx.currentTime, name = DEFAULT_CHIME) {
  const spec = CHIMES[name] || CHIMES[DEFAULT_CHIME];
  const shift = ok ? 1 : 0.5;
  const out = ctx.createGain(), tone = ctx.createBiquadFilter();
  out.gain.value = spec.level * (ok ? 1 : 0.8);
  tone.type = "lowpass";
  tone.frequency.value = 5200;
  out.connect(tone).connect(ctx.destination);
  for (const [freq, delay, length, voice] of spec.notes) strike(ctx, out, freq * shift, at + delay, length, voice);
  return Math.max(...spec.notes.map(([, delay, length]) => delay + length));
}

if (typeof module !== "undefined") module.exports = { chime, CHIMES, VOICES, DEFAULT_CHIME };
