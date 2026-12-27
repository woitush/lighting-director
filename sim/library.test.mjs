import { test } from "node:test";
import assert from "node:assert/strict";
import { filterTracks, sortTracks, fmtDate, fmtLen } from "./library.js";

const DAY = 86400, NOW = 1_800_000_000;
const T = [
  { path: "H:\\A - One.mp3", artist: "A", title: "One", play_count: 12, last_play: NOW - DAY, first_seen: NOW - 100 * DAY, show: "nagrany", has_grid: true },
  { path: "H:\\B - Two.mp3", artist: "B", title: "Two", play_count: 0, last_play: null, first_seen: NOW - 3 * DAY, show: "wygenerowany", has_grid: true },
  { path: "I:\\C - Three.mp3", artist: "C", title: "Three", play_count: 3, last_play: NOW - 9 * DAY, first_seen: NOW - 40 * DAY, show: "brak", has_grid: false },
];
const paths = rows => rows.map(r => r.path);

test("no show means none of your own: generated or none at all", () => {
  assert.deepEqual(paths(filterTracks(T, { view: "noshow", now: NOW })), ["H:\\B - Two.mp3", "I:\\C - Three.mp3"]);
});

test("recently added is the last 30 days, newest first; recently played only played ones, latest first", () => {
  assert.deepEqual(paths(filterTracks(T, { view: "added", now: NOW })), ["H:\\B - Two.mp3"]);
  assert.deepEqual(paths(filterTracks(T, { view: "played", now: NOW })), ["H:\\A - One.mp3", "I:\\C - Three.mp3"]);
});

test("a list keeps its order and shows tracks missing from the databases", () => {
  const rows = filterTracks(T, { view: "list", list: ["i:/c - three.mp3", "H:\\Gone - Song.mp3", "H:\\A - One.mp3"], now: NOW });
  assert.deepEqual(rows.map(r => [r.artist, r.title, !!r.missing]), [["C", "Three", false], ["Gone", "Song", true], ["A", "One", false]]);
});

test("search matches every word in artist, title or path", () => {
  assert.deepEqual(paths(filterTracks(T, { view: "all", q: "one a", now: NOW })), ["H:\\A - One.mp3"]);
  assert.deepEqual(filterTracks(T, { view: "all", q: "nothing", now: NOW }), []);
});

test("sorting by plays puts the most played first and unknown values last either way", () => {
  const rows = [...T, { path: "x", artist: "D", title: "?", play_count: null }];
  assert.deepEqual(sortTracks(rows, "play_count", -1).map(r => r.artist), ["A", "C", "B", "D"]);
  assert.deepEqual(sortTracks(rows, "play_count", 1).map(r => r.artist), ["B", "C", "A", "D"]);
  assert.deepEqual(sortTracks(rows, "artist", 1).map(r => r.artist), ["A", "B", "C", "D"]);
});

test("dates and lengths read like in VirtualDJ", () => {
  assert.equal(fmtDate(null), "—");
  assert.match(fmtDate(1797945656), /^\d\d\.\d\d\.2026$/);
  assert.equal(fmtLen(174.5), "2:54");
  assert.equal(fmtLen(null), "—");
});

test("search ignores accents and Polish letters, both ways", () => {
  const rows = [{ path: "H:\\x.mp3", artist: "Piëtro", title: "Żółty Łoś" }, { path: "H:\\y.mp3", artist: "Pietro", title: "Zolty Los" }];
  for (const q of ["pietro", "PIËTRO", "zolty los", "żółty łoś"]) assert.equal(filterTracks(rows, { q }).length, 2, q);
});
