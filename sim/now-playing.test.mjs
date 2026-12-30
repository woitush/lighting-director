import { test } from "node:test";
import assert from "node:assert/strict";
import { nowPlaying } from "./now-playing.js";

test("shows track, the upcoming section and time remaining with readable rounding", () => {
  const audience = { title: " Track ", other: "Second", playing: true, remaining_s: 61.2, next: { kind: "groove", seconds: 5.2 } };
  assert.deepEqual(nowPlaying({ audience }, .25), { title: "Track", other: "Second", next: "Groove za 0:05", remaining: "1:01" });
  assert.equal(nowPlaying({ audience }, 5).next, "Groove za 0:05");
  assert.equal(nowPlaying({ audience: { ...audience, playing: false } }, .25).remaining, "1:02");
});

test("leaves out empty data and duplicate track titles", () => {
  assert.equal(nowPlaying({ audience: { title: "  " } }), null);
  assert.deepEqual(nowPlaying({ audience: { title: "Track", other: " TRACK ", remaining_s: null, next: null } }),
    { title: "Track", other: "", next: "", remaining: "" });
});

test("leaves the TV entirely dark during visual blackout and laser-only cues", () => {
  const audience = { title: "Track", playing: true };
  assert.equal(nowPlaying({ audience, control: { black: true } }), null);
  assert.equal(nowPlaying({ audience, laser_only: true, control: { black: false } }), null);
  assert.equal(nowPlaying({ audience, laser_only: false, control: { black: false } }).title, "Track");
});
