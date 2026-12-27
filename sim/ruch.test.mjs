import test from "node:test";
import assert from "node:assert/strict";
import { AIR, HEAD_PAN_DEG_S, beamIn, turn } from "./ruch.js";

const head = { pan_range_deg: 528, tilt_range_deg: 185 };

test("a head turns at its own speed and stops where it was sent", () => {
  const degrees = v => v / 65535 * head.pan_range_deg;
  let at = [0, 0];
  at = turn(at, [65535, 100], 0.5, head);
  assert.ok(Math.abs(degrees(at[0]) - HEAD_PAN_DEG_S / 2) < 1e-6);
  assert.equal(at[1], 100);
  for (let i = 0; i < 10; i++) at = turn(at, [65535, 100], 0.5, head);
  assert.deepEqual(at, [65535, 100]);
});

test("clear air leaves only a trace of the beams, smoke brings them out without a jump", () => {
  assert.ok(beamIn(0, 0.22) < 0.06 * beamIn(AIR, 0.22));
  assert.ok(Math.abs(beamIn(AIR - 1e-9, 0.22) - beamIn(AIR, 0.22)) < 1e-6);
  assert.ok(Math.abs(beamIn(1, 0.22) - 1.22) < 1e-9);
  for (let h = 0; h < 1; h += 0.05) assert.ok(beamIn(h + 0.05, 0.22) > beamIn(h, 0.22));
});
