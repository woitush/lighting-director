import assert from "node:assert/strict";
import { test } from "node:test";
import { stageWave, waveWindow } from "./stage-wave.js";
import { decodeStageWave, prepareStageWave, stageWaveTiles } from "./stage-wave-data.js";

test("the track moves under the centre without wrapping its ends", () => {
  assert.deepEqual(waveWindow(0, 100, 900), { start: 0, end: 4.5, x: 450, width: 450 });
  assert.deepEqual(waveWindow(30, 100, 900), { start: 25.5, end: 34.5, x: 0, width: 900 });
  assert.deepEqual(waveWindow(100, 100, 900), { start: 95.5, end: 100, x: 0, width: 450 });
});

test("the envelope retains quiet, band proportions and attack tips at the source time", () => {
  const peaks = Uint8Array.of(0, 175, 255);
  const bands = { low: Uint8Array.of(0, 60, 110), mid: Uint8Array.of(0, 110, 30), high: Uint8Array.of(0, 30, 80) };
  const wave = prepareStageWave(decodeStageWave({ peak: peaks, length_s: 2, bands }));
  assert.equal(wave.radius[0], 0);
  assert.ok(wave.radius[2] > wave.radius[1] && wave.radius[2] < 0.94);
  assert.ok(wave.bass[2] > wave.bass[1]);
  assert.ok(wave.mids[2] < wave.mids[1]);
  assert.ok(wave.attacks[1] > 0);
  assert.equal(decodeStageWave({ peak: peaks, length_s: 2, bands: { ...bands, low: "invalid" } }).bands, null);
});

const tileContext = () => ({
  createLinearGradient: () => ({ addColorStop() {} }),
  beginPath() {}, moveTo() {}, lineTo() {}, closePath() {}, fill() {}, stroke() {},
});

test("drawing long tracks creates only bounded nearby tiles and reuses them", () => {
  const wave = prepareStageWave(decodeStageWave({ peak: new Uint8Array(63000).fill(180), length_s: 420 }));
  const created = [], parts = [];
  const tiles = stageWaveTiles(wave, 160, () => {
    const tile = { getContext: tileContext };
    created.push(tile);
    return tile;
  });
  const ctx = { drawImage: (...args) => parts.push(args.slice(1)) };
  tiles.paint(ctx, 10, 19, 0, 900, 160);
  assert.equal(created.length, 2);
  tiles.paint(ctx, 10.1, 19.1, 0, 900, 160);
  assert.equal(created.length, 2);
  tiles.paint(ctx, 400, 409, 0, 900, 160);
  assert.equal(created.length, 4);
  assert.ok(created.every(tile => tile.width < 2052));
  assert.ok(parts.every(part => part.every(Number.isFinite)));
});

test("playback scrolls a single strip, ignores an old fetch and freezes on pause", async t => {
  const parts = [], pending = new Map(), frames = new Map();
  const media = { matches: false, addEventListener() {} };
  const events = {};
  let now = 100, key = 0, strips = 0;
  t.mock.method(performance, "now", () => now);
  const globals = {
    window: { devicePixelRatio: 1, matchMedia: () => media },
    document: { hidden: false, addEventListener: (name, fn) => { events[name] = fn; },
      createElement: () => { strips++; return { getContext: tileContext }; } },
    ResizeObserver: class { observe() {} },
    requestAnimationFrame: fn => { frames.set(++key, fn); return key; },
    cancelAnimationFrame: id => frames.delete(id),
  };
  const old = Object.fromEntries(Object.keys(globals).map(key => [key, globalThis[key]]));
  Object.assign(globalThis, globals);
  t.after(() => Object.assign(globalThis, old));

  const canvas = {
    clientWidth: 900, clientHeight: 140,
    getContext: () => ({ clearRect() {}, drawImage: (...args) => parts.push(args.slice(1)) }),
  };
  const wave = stageWave(canvas, (id, signal) => new Promise(resolve => pending.set(id, { resolve, signal })));
  const push = (id, position_s, playing) => wave.push({ audience: { wave_id: id, position_s, playing } });
  push("old", 30, true);
  push("new", 30, true);
  assert.equal(pending.get("old").signal.aborted, true);
  const response = { wave: { peak: new Uint8Array(3600).fill(140), length_s: 100 } };
  pending.get("old").resolve(response);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(canvas.hidden, true);
  pending.get("new").resolve(response);
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(canvas.hidden, false);
  assert.equal(strips, 1);
  const initial = parts.at(-1)[0];
  now += 45;
  const [id, fn] = frames.entries().next().value;
  frames.delete(id);
  fn(now);
  assert.ok(parts.at(-1)[0] > initial);
  assert.equal(parts.at(-1)[4], 0);
  push("new", 42, false);
  assert.equal(parts.at(-1)[0], 1 + (37.5 - 36) * 36);
  assert.equal(strips, 2);
  for (const fn of [...frames.values()]) fn(now + 50);
  assert.equal(parts.at(-1)[0], 1 + (37.5 - 36) * 36);
  push("new", 42, true);
  assert.equal(frames.size > 0, true);
  document.hidden = true;
  events.visibilitychange();
  assert.equal(frames.size, 0);
  wave.clear();
  assert.equal(canvas.hidden, true);
});
