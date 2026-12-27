import { test } from "node:test";
import assert from "node:assert/strict";
import { decode } from "./decode.js";

const cal = { head: { wheel: { white: 0, red: 10 }, shutter_open: 255, pan_range_deg: 540, tilt_range_deg: 270, pan_offset_deg: 0, tilt_zero_down: true } };
const one = (f) => ({ calibration: cal, fixtures: [{ start: 1, width: 3, ...f }] });
const frame = (values) => { const dmx = new Uint8Array(512); values.forEach((v, i) => { dmx[i] = v; }); return dmx; };

test("a PAR without a dimmer: its colours carry the level", () => {
  const got = decode(frame([128, 0, 0]), one({ key: "p", kind: "par", channels: { red: 1, green: 2, blue: 3 } })).p;
  assert.ok(Math.abs(got.intensity - 128 / 255) < 1e-9 && got.on);
  assert.deepEqual(got.color, [1, 0, 0]);
  assert.equal(decode(frame([]), one({ key: "p", kind: "par", channels: { red: 1, green: 2, blue: 3 } })).p.on, false);
});

test("a head without a shutter and with colours of its own", () => {
  const got = decode(frame([0, 0, 255, 0, 255, 0]), one({ key: "h", kind: "head", channels: { pan: 1, tilt: 2, dimmer: 3, red: 4, green: 5, blue: 6 } })).h;
  assert.equal(got.intensity, 1);
  assert.deepEqual(got.color, [0, 1, 0]);
});

test("a laser counts as lit when any of its channels is, also one without a name", () => {
  const laser = one({ key: "l", kind: "laser", width: 8, channels: { mode: 1 } });
  assert.equal(decode(frame([0, 0, 0, 0, 0, 0, 0, 9]), laser).l.on, true);
  assert.equal(decode(frame([0, 0, 0, 0, 0, 0, 0, 0, 9]), laser).l.on, false);
});
