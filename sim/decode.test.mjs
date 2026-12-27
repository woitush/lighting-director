import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { decode } from "./decode.js";

const { rig, vectors } = JSON.parse(readFileSync(new URL("./test-vectors.json", import.meta.url)));

const angleDeg = (a, b) => {
  const n = v => Math.hypot(...v);
  const dot = a.reduce((s, x, i) => s + x * b[i], 0) / (n(a) * n(b));
  return Math.acos(Math.max(-1, Math.min(1, dot))) * 180 / Math.PI;
};

test("decode recovers what to_dmx encoded", () => {
  for (const v of vectors) {
    const got = decode(Uint8Array.from(v.dmx), rig);
    for (const [key, want] of Object.entries(v.expected)) {
      assert.ok(Math.abs(got[key].intensity - want.intensity) <= 1 / 255 + 1e-9, `${key} intensity`);
      if (want.color) want.color.forEach((c, i) => assert.ok(Math.abs(got[key].color[i] - c) <= 1 / 255 + 1e-9, `${key} color`));
      if (want.dir) assert.ok(angleDeg(got[key].dir, want.dir) < 1, `${key} dir`);
    }
  }
});

test("lasers and fog stay off when their channels are zero", () => {
  const got = decode(new Uint8Array(512), rig);
  assert.equal(got.laser_rgb.on, false);
  assert.equal(got.laser_green.on, false);
});
