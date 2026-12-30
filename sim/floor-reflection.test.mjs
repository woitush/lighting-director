import assert from "node:assert/strict";
import { test } from "node:test";
import { reflectionSize } from "./floor-reflection.js";

test("the mirror buffer follows the camera aspect and stays bounded on a large display", () => {
  assert.deepEqual(reflectionSize(960, 650), [320, 217]);
  assert.deepEqual(reflectionSize(3840, 2160), [480, 270]);
  assert.deepEqual(reflectionSize(1080, 1920), [180, 320]);
  assert.deepEqual(reflectionSize(1, 1), [2, 2]);
});
