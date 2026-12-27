import { test } from "node:test";
import assert from "node:assert/strict";
import { roomHit } from "./roomhit.js";

const room = { W: 5, D: 4, H: 2.6 };
const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} != ${b}`);

test("straight down from the ceiling lands on the floor", () => {
  const h = roomHit([1, 1, 2.5], [0, 0, -1], room);
  near(h.dist, 2.5); assert.deepEqual(h.normal, [0, 0, 1]); near(h.point[2], 0);
});

test("a beam aimed at a side wall stops at that wall", () => {
  const h = roomHit([1, 2, 2.5], [1, 0, 0], room);
  near(h.dist, 4); assert.deepEqual(h.normal, [-1, 0, 0]); near(h.point[0], 5);
});

test("a slanted beam hits whichever surface comes first", () => {
  const s = Math.SQRT1_2;
  const h = roomHit([4.5, 2, 2.5], [s, 0, -s], room);
  near(h.dist, 0.5 / s); assert.deepEqual(h.normal, [-1, 0, 0]); near(h.point[2], 2.0);
});

test("an unnormalised direction still gives distance in metres", () => {
  near(roomHit([1, 1, 2.5], [0, 0, -2], room).dist, 2.5);
});

test("pointing up hits the ceiling", () => {
  const h = roomHit([2, 2, 2.5], [0, 0, 1], room);
  near(h.dist, 0.1); assert.deepEqual(h.normal, [0, 0, -1]);
});
