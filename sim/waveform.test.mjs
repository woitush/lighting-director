import test from "node:test";
import assert from "node:assert/strict";
import { prepare, columns, paint, WAVE, AXIS } from "./waveform.js";

const N = 1500, RATE = 150;
const rows = make => Object.fromEntries(["low", "mid", "high"].map(key => [key, Uint8Array.from({ length: N }, (_, i) => make(key, i))]));
// 10 s at 150 a second, as real music measures: 0-4 s a quiet voice, 4-10 s loud with a kick every half second.
const music = (key, i) => {
  const loud = i >= 600, kick = loud && i % 75 < 15;
  return { low: kick ? 230 : loud ? 70 : 3, mid: loud ? 90 : 30, high: loud ? 55 : 5 }[key];
};
const track = (make = music, more = {}) => prepare({ rate: RATE, n: N, ...rows(() => 128), display: { ...rows(make), ...more } });
const sum = a => a.reduce((x, y) => x + y, 0), avg = (a, i, j) => sum(a.slice(i, j)) / (j - i);
const draw = (c, W, H) => { const px = new Uint8ClampedArray(W * H * 4); paint(px, c, W, H); return px; };
const near = (px, W, x, y, hex) => [1, 3, 5].every((at, k) => Math.abs(px[(y * W + x) * 4 + k] - parseInt(hex.slice(at, at + 2), 16)) < 12) && px[(y * W + x) * 4 + 3] > 240;

test("a break has almost nothing under the line, a drop has a lot", () => {
  const c = columns(track(), 0, 10, 100);
  assert.ok(avg(c.low, 45, 95) > 8 * avg(c.low, 5, 35));
  assert.ok(avg(c.mid, 45, 95) > 2 * avg(c.mid, 5, 35));
});

test("in a loud part all three bands can be seen, although the bass carries most of the energy", () => {
  const c = columns(track(), 5, 9, 200);
  for (const key of ["low", "mid", "high"]) assert.ok(avg(c[key], 0, 200) > 0.25, key);
});

test("a track without high notes shows none: the bands are not blown up to the same size", () => {
  const c = columns(track((key, i) => key === "high" ? 2 : music(key, i)), 5, 9, 200), usual = columns(track(), 5, 9, 200);
  assert.ok(avg(c.high, 0, 200) < 0.12 && avg(c.high, 0, 200) < 0.2 * avg(usual.high, 0, 200));
});

test("bass lies under the line in blue, the middle over it, the high bands on top", () => {
  const W = 40, H = 120, c = columns(track(() => 100), 1, 9, W), px = draw(c, W, H), axis = Math.round(H * AXIS);
  assert.ok(near(px, W, 20, axis + 5, WAVE.low) && near(px, W, 20, axis - 5, WAVE.mid));
  const top = Math.round(axis - 0.55 * c.mid[20] * (axis - 3) - 4);
  assert.ok(near(px, W, 20, top, WAVE.high));
});

test("close up every kick stands apart and there are no steps", () => {
  const c = columns(track(), 5, 6, 1000);
  assert.ok(c.near && c.low[60] > 2 * c.low[300]);
  assert.ok(c.low.every((v, x) => !x || Math.abs(v - c.low[x - 1]) < 0.2));
});

test("over a whole track the beats do not flicker against the pixels, yet the loudest moment is kept", () => {
  const long = 45000, beat = Uint8Array.from({ length: long }, (_, i) => i % 66 < 15 ? 230 : 40);
  const p = prepare({ rate: RATE, n: long, display: { low: beat, mid: beat, high: beat } });
  const c = columns(p, 0, 300, 1600), body = c.low.slice(10, -10);
  assert.ok(Math.max(...body) - Math.min(...body) < 0.25);
  assert.ok(avg(c.lowPeak, 10, 1590) > 1.5 * avg(c.low, 10, 1590));
});

test("a short hit is white and is still there when the view is far away", () => {
  const transient = new Uint8Array(N); transient[750] = 230;
  const W = 50, H = 100, c = columns(track(() => 60, { transient }), 0, 10, W), px = draw(c, W, H);
  assert.ok(c.accent[25] > 0.85 && c.accent[24] === 0);
  const white = x => { let n = 0; for (let y = 0; y < H; y++) { const i = (y * W + x) * 4; if (px[i] > 180 && px[i + 1] > 180 && px[i + 2] > 180 && px[i + 3] > 60) n++; } return n; };
  assert.ok(white(25) > 0 && white(24) === 0);
});

test("the same place looks the same at another zoom, and past the ends there is nothing", () => {
  const p = track(() => 100), a = columns(p, 0, 8, 80), b = columns(p, 4, 8, 80);
  assert.ok(Math.abs(a.mid[60] - b.mid[40]) < 1e-6);
  const c = columns(p, -2, 12, 140);
  assert.equal(sum(c.low.slice(0, 19)) + sum(c.lowPeak.slice(121)), 0);
});

test("silence and an older saved picture without the common scale break nothing", () => {
  const none = { rate: RATE, n: 10, low: new Uint8Array(10), mid: new Uint8Array(10), high: new Uint8Array(10) };
  assert.equal(sum(draw(columns(prepare(none), 0, 1, 8), 8, 8)), 0);
  const old = columns(prepare({ rate: RATE, n: N, ...rows(() => 200) }), 0, 10, 50);
  assert.ok(old.low[20] > 0.3 && old.mid[20] > 0.3 && old.high[20] > 0.3 && old.low[20] <= 1);
});
