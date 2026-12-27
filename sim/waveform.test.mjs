import test from "node:test";
import assert from "node:assert/strict";
import { prepare, columns, paint, LOOKS } from "./waveform.js";

// 10 s at 150 a second: 0-4 s quiet voice, 4-10 s loud with a kick every half second.
const N = 1500, RATE = 150;
const track = () => {
  const w = { rate: RATE, n: N, low: new Uint8Array(N), mid: new Uint8Array(N), high: new Uint8Array(N) };
  for (let i = 0; i < N; i++) {
    const loud = i >= 600, kick = loud && i % 75 < 15;
    w.low[i] = kick ? 255 : loud ? 60 : 0; w.mid[i] = loud ? 120 : 90; w.high[i] = loud ? 100 : 20;
  }
  return prepare(w);
};
const sum = a => a.reduce((x, y) => x + y, 0), avg = (a, i, j) => sum(a.slice(i, j)) / (j - i);

test("the whole track: the loud part stands far above the quiet one", () => {
  const c = columns(track(), 0, 10, 100);
  assert.ok(avg(c.h, 45, 95) > 3 * avg(c.h, 5, 35));
  assert.ok(Math.max(...c.h) <= 1);
});
test("close up: a kick is higher than what is between the kicks, and it is mostly bass", () => {
  const c = columns(track(), 5, 6, 1000);              // more pixels than values: a smooth line
  assert.ok(c.h[60] > 2 * c.h[300] && c.low[60] > 0.6 && c.low[300] < 0.5);
  assert.ok(c.h.every((v, x) => !x || Math.abs(v - c.h[x - 1]) < 0.2), "no steps");
});
test("the shares of the bands add up to one, and past the ends of the track there is nothing", () => {
  const c = columns(track(), -2, 12, 140);
  for (let x = 0; x < 140; x++) if (c.h[x]) assert.ok(Math.abs(c.low[x] + c.mid[x] + c.high[x] - 1) < 1e-5);
  assert.equal(sum(c.h.slice(0, 19)), 0); assert.equal(sum(c.h.slice(121)), 0);
});
test("silence draws nothing and breaks nothing", () => {
  const p = prepare({ rate: RATE, n: 10, low: new Uint8Array(10), mid: new Uint8Array(10), high: new Uint8Array(10) }), px = new Uint8ClampedArray(8 * 8 * 4);
  for (const look of Object.keys(LOOKS)) paint(px, columns(p, 0, 1, 8), 8, 8, look);
  assert.equal(sum(px), 0);
});
test("both looks keep inside the picture; bass is blue, and the layers lie on the bottom line", () => {
  const W = 60, H = 40, c = columns(track(), 4, 10, W);
  for (const look of Object.keys(LOOKS)) {
    const px = new Uint8ClampedArray(W * H * 4); paint(px, c, W, H, look);
    const x = c.low.indexOf(Math.max(...c.low)), at = y => [...px.slice((y * W + x) * 4, (y * W + x) * 4 + 4)];
    const [r, , b, a] = at(look === "layers" ? H - 1 : H / 2);
    assert.ok(a === 255 && b > 200 && r < 80, `${look}: ${at(H / 2)}`);
  }
});
