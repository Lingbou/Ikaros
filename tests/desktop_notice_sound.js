"use strict";
// The notice's chime, scheduled on a recording stand-in for Web Audio: no sound device, no Electron.
const assert = require("node:assert/strict");
const path = require("node:path");
const { chime, CHIMES, DEFAULT_CHIME } = require(path.join(__dirname, "..", "desktop", "notice-sound.js"));

function fakeContext() {
  const ctx = { currentTime: 10, destination: { name: "out" }, oscillators: [], gains: [] };
  const node = (extra) => ({ connect: (to) => to, ...extra });
  const param = () => {
    const p = { value: 0, events: [] };
    p.setValueAtTime = (v, t) => p.events.push(["set", v, t]);
    p.exponentialRampToValueAtTime = (v, t) => p.events.push(["ramp", v, t]);
    return p;
  };
  ctx.createOscillator = () => {
    const osc = node({ type: "", frequency: param(), start(t) { this.at = t; }, stop(t) { this.end = t; } });
    ctx.oscillators.push(osc);
    return osc;
  };
  ctx.createGain = () => { const gain = node({ gain: param() }); ctx.gains.push(gain); return gain; };
  ctx.createBiquadFilter = () => node({ type: "", frequency: param() });
  return ctx;
}

assert.ok(DEFAULT_CHIME in CHIMES);
for (const name of Object.keys(CHIMES)) {
  let okPitch = null;
  for (const ok of [true, false]) {
    const ctx = fakeContext();
    const length = chime(ctx, ok, ctx.currentTime, name);
    assert.ok(length > 0.2 && length <= 1.5, `${name}: short, a chime and not a melody`);
    assert.ok(ctx.oscillators.length > 0);
    for (const osc of ctx.oscillators) {
      assert.equal(osc.type, "sine");
      assert.ok(osc.at >= ctx.currentTime, `${name}: nothing is scheduled in the past`);
      assert.ok(osc.end <= ctx.currentTime + length + 0.05, `${name}: everything stops when the chime ends`);
    }
    for (const gain of ctx.gains.slice(1)) {
      const [start, attack, fade] = gain.gain.events;
      assert.ok(start[0] === "set" && start[1] > 0, "exponential ramps never start from zero");
      assert.ok(attack[2] - start[2] <= 0.01, `${name}: struck at once`);
      assert.ok(fade[1] <= 0.001, `${name}: fades to silence, with no click at the end`);
    }
    assert.ok(ctx.gains[0].gain.value <= 0.3, `${name}: quiet, a notice and not an alarm`);
    const pitch = Math.min(...ctx.oscillators.map((o) => o.frequency.value || o.frequency.events[0][1]));
    if (ok) okPitch = pitch;
    else assert.ok(pitch < okPitch, `${name}: a reply that did not finish sounds lower`);
  }
}
const unknown = fakeContext();
chime(unknown, true, unknown.currentTime, "no-such-chime");
assert.ok(unknown.oscillators.length > 0, "an unknown name plays the default");
console.log("ok");
