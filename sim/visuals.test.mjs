import { test } from "node:test";
import assert from "node:assert/strict";
import { visualTimeline, drawVisual, visualBlack } from "./visuals.js";

test("the TV loop follows the musical section and advances at the new tempo", () => {
  const tv = visualTimeline();
  tv.push({ visual: { section: "break", bar: 17, bars_per_second: .5, playing: true } }, 0);
  assert.equal(tv.frame(0).key, "break");
  assert.equal(tv.frame(500).beat, 65);
  tv.push({ visual: { section: "drop", bar: 33, bars_per_second: .625, playing: true, colors: [[255, 0, 0]] } }, 500);
  assert.equal(tv.frame(700).key, "drop");
  assert.equal(tv.frame(700).beat, 128.5);
  assert.equal(tv.frame(700).colors[0], "#ff0000");
  tv.push({ visual: { section: "drop", bar: 33.25, bars_per_second: .625, playing: false } }, 900);
  assert.equal(tv.frame(2900).beat, 129);
});

test("holding a loop keeps its bank while next advances the variant and Auto follows the section again", () => {
  const tv = visualTimeline();
  const push = (section, bar, hold = false, step = 0) => tv.push({ visual: { section, bar, control: { hold, step } } }, 0);
  push("groove", 9);
  const { variant } = tv.frame(0);
  push("build", 21, true);
  assert.equal(tv.frame(0).key, "groove");
  assert.equal(tv.frame(0).variant, variant);
  push("drop", 25, true, 1);
  assert.equal(tv.frame(0).key, "groove");
  assert.equal(tv.frame(0).variant, (variant + 1) % 4);
  push("drop", 25);
  assert.equal(tv.frame(0).key, "drop");
});

test("laser-only cues black out the monitor independently of the manual blackout", () => {
  const tv = visualTimeline(), rects = [];
  const ctx = { fillRect(x, y, w, h) { rects.push([this.fillStyle, x, y, w, h]); } };
  tv.push({ visual: { section: "drop", bar: 20, laser_only: true, control: { black: false } } }, 0);
  drawVisual(ctx, 200, 100, tv.frame(0));
  assert.deepEqual(rects, [["#000", 0, 0, 200, 100]]);
  tv.push({ visual: { section: "drop", bar: 21, laser_only: false, control: { black: false } } }, 100);
  assert.equal(tv.frame(100).black, false);
  tv.push({ visual: { section: "drop", bar: 22, laser_only: false, control: { black: true } } }, 200);
  assert.equal(tv.frame(200).black, true);
});

const cue = (id, bar, strength = 1) => ({ id, bar, strength });
const feed = (tv, ms, bar, options = {}) => tv.push({ visual: {
  section: "drop", bar, accents: [], bars_per_second: .5, playing: true, accent_source: "a", ...options,
} }, ms);

test("two off-grid events are distinct and repeating SSE does not re-trigger an old event", () => {
  const tv = visualTimeline();
  const accents = [cue("one", 9.18, .8), cue("two", 9.29, .6), cue("one", 9.18, .8)];
  feed(tv, 0, 9.125, { accents });
  assert.equal(tv.frame(100).accent, 0);
  assert.equal(tv.frame(141).accent, .8);
  const before = tv.frame(190).accent;
  assert.ok(before > 0 && before < .8);
  feed(tv, 190, 9.22, { accents });
  assert.equal(tv.frame(190).accent, before);
  assert.equal(tv.frame(302).accent, 0);
  assert.equal(tv.frame(363).accent, .6);
  feed(tv, 460, 9.355, { accents });
  assert.equal(tv.frame(600).accent, 0);
});

test("30 FPS can see each shorter impulse even between frames, and tempo changes scale the cue clock", () => {
  const tv = visualTimeline();
  feed(tv, 0, 8.00, { bars_per_second: .725, accents: [cue("beat", 8.073)] });
  assert.equal(tv.frame(100).accent, 0);
  assert.ok(tv.frame(1000 * 4 / 30).accent > .8);
  assert.equal(tv.frame(330).accent, 0);
});

test("duplicated clock packets cannot rewind the playback cursor or keep stale impulses running", () => {
  const tv = visualTimeline();
  const frame = { accents: [cue("one", 9.02), cue("late", 9.30)] };
  feed(tv, 0, 9, frame);
  const before = tv.frame(140).beat;
  feed(tv, 140, 9, frame);
  assert.equal(tv.frame(140).beat, before);
  feed(tv, 650, 9, frame);
  assert.equal(tv.frame(665).accent, 0);
  assert.equal(tv.frame(665).beat, tv.frame(800).beat);
});

test("seek and deck changes suppress tail events; explicit replay can cross a new event", () => {
  const tv = visualTimeline();
  feed(tv, 0, 9, { accents: [cue("old", 9.05)] });
  assert.ok(tv.frame(135).accent > .8);
  feed(tv, 150, 15.10, { accents: [cue("past-on-seek", 15.05), cue("new", 15.14)] });
  assert.equal(tv.frame(160).accent, 0);
  assert.ok(tv.frame(258).accent > .8);
  feed(tv, 300, 15.16, { accent_source: "b", accents: [cue("new", 15.14)] });
  assert.equal(tv.frame(310).accent, 0);
  feed(tv, 500, 9, { accent_source: "a", accents: [cue("old", 9.05)] });
  assert.ok(tv.frame(635).accent > .8);
});

test("pause and stream gaps stop pulses and do not replay stale cues after reconnecting", () => {
  const tv = visualTimeline();
  feed(tv, 0, 9, { accents: [cue("first", 9.05)] });
  feed(tv, 130, 9.065, { playing: false, accents: [cue("first", 9.05)] });
  assert.equal(tv.frame(140).accent, 0);
  assert.equal(tv.frame(700).beat, tv.frame(130).beat);
  feed(tv, 750, 9.065, { accents: [cue("first", 9.05), cue("second", 9.10)] });
  assert.equal(tv.frame(760).accent, 0);
  assert.ok(tv.frame(850).accent > .8);
  feed(tv, 900, 9.14, { accents: [cue("late", 9.43)] });
  assert.equal(tv.frame(1510).accent, 0);
  assert.equal(tv.frame(1510).beat, tv.frame(1800).beat);
  feed(tv, 1700, 9.45, { accents: [cue("late", 9.43)] });
  assert.equal(tv.frame(1705).accent, 0);
});

test("shared blackout masks accent energy, and waking the TV does not play an old impulse", () => {
  const tv = visualTimeline({ reducedMotion: () => true });
  assert.equal(visualBlack({ stage_dark: true }), true);
  assert.equal(visualBlack({ hits: 0 }), false);
  feed(tv, 0, 9, { accents: [cue("hidden", 9.1)] });
  feed(tv, 130, 9.065, { stage_dark: true, accents: [cue("hidden", 9.1)] });
  assert.equal(tv.frame(230).black, true);
  assert.equal(tv.frame(230).accent, 0);
  feed(tv, 270, 9.135, { accents: [cue("hidden", 9.1), cue("later", 9.22, .5)] });
  assert.equal(tv.frame(280).black, false);
  assert.equal(tv.frame(280).accent, 0);
  assert.ok(tv.frame(468).accent > .42);
  assert.equal(tv.frame(468).reducedMotion, true);
});

test("the latest EQ applies to queued percussion and leaves hand-placed cues intact", () => {
  const tv = visualTimeline();
  const accents = [
    { ...cue("hat", 9.05), kind: "hat" },
    { ...cue("clap", 9.20, .8), kind: "clap" },
    { ...cue("hand", 9.20, .6), kind: "manual" },
  ];
  feed(tv, 0, 9, { accents });
  feed(tv, 40, 9.02, { accents, accent_gains: { hat: 0, clap: .25 } });
  assert.equal(tv.frame(125).accent, 0);
  feed(tv, 380, 9.19, { accents, accent_gains: { hat: 0, clap: .25 } });
  assert.equal(tv.frame(430).accent, .6);
});

test("the TV pattern follows the color deck's section while the accents follow a different deck", () => {
  const tv = visualTimeline();
  feed(tv, 0, 40, { start_bar: 9, section_bar: 10, accents: [cue("kick", 40.1)] });
  assert.equal(tv.frame(0).variant, 0);
  assert.ok(tv.frame(230).accent > .7);
  feed(tv, 250, 40.125, { start_bar: 9, section_bar: 17 });
  assert.equal(tv.frame(250).variant, 1);
});
