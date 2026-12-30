import assert from "node:assert/strict";
import { test } from "node:test";
import { goboFor, laserPreviewShape, showingLaser, viewsOf } from "./scene.js";

test("the projected gobo uses a recognized pattern and the configured DMX byte", () => {
  const head = { gobos: { open: 0, dots: 30, rings: 50, split: 90, unknown: 100 } };
  assert.equal(goboFor(head, 30), "dots");
  assert.equal(goboFor(head, 50), "rings");
  assert.equal(goboFor(head, 90), "split");
  assert.equal(goboFor(head, 51), "open");
  assert.equal(goboFor(head, 100), "open");
  assert.equal(goboFor({}, 90), "open");
});

test("a laser blink can preserve its preset data with the calibrated shutter off", () => {
  const preset = { name: "Fan", channels: { 3: 101, 5: 73 }, off_channel: 3 };
  const start = 80, frame = new Uint8Array(512);
  frame[start + 3 - 2] = 101;
  frame[start + 5 - 2] = 73;
  assert.deepEqual(showingLaser([preset], frame, start), { preset, on: true });
  frame[start + 3 - 2] = 0;
  assert.deepEqual(showingLaser([preset], frame, start), { preset, on: false });
  frame[start + 5 - 2] = 72;
  assert.deepEqual(showingLaser([preset], frame, start), { preset: undefined, on: false });
});

test("the simulated figure follows preview metadata or a known preset name", () => {
  assert.equal(laserPreviewShape({ name: "Zielony wachlarz" }), "fan");
  assert.equal(laserPreviewShape({ name: "Green star", preview: { shape: "line" } }), "line");
  assert.equal(laserPreviewShape({ name: "Preset 1" }), "default");
  assert.equal(laserPreviewShape(undefined), "default");
});

test("the parkiet camera sits low inside a room and looks toward the opposite side", () => {
  const room = { width_m: 5.84, depth_m: 2.57, ceiling_m: 2.6 };
  const { floor, all } = viewsOf(room);
  assert(floor.from[2] <= 1.15 && floor.from[2] < all.from[2]);
  assert(floor.from[0] < room.width_m && floor.from[1] < room.depth_m);
  assert(floor.at[0] < floor.from[0] && floor.at[1] < floor.from[1]);
});
