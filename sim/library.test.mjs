import { test } from "node:test";
import assert from "node:assert/strict";
import { filterTracks, sortTracks, together, bestFirst, fmtDate, fmtLen } from "./library.js";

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

test("tracks whose file is gone stay out of the way, and have their own list", () => {
  const rows = [...T, { path: "I:\\D - Gone.mp3", artist: "D", title: "Gone", play_count: 5, last_play: NOW, first_seen: NOW, show: "brak", gone: true }];
  for (const view of ["all", "added", "played", "noshow"]) assert.ok(!paths(filterTracks(rows, { view, now: NOW })).includes("I:\\D - Gone.mp3"), view);
  assert.deepEqual(paths(filterTracks(rows, { view: "gone", now: NOW })), ["I:\\D - Gone.mp3"]);
  assert.deepEqual(paths(filterTracks(rows, { view: "list", list: ["I:\\D - Gone.mp3"], now: NOW })), ["I:\\D - Gone.mp3"]);
});

test("the last sessions together: the newest first, every track once", () => {
  const s = [{ name: "2026-12-22", paths: ["H:\\B.mp3", "H:\\A.mp3"] }, { name: "2026-12-19", paths: ["h:/a.mp3", "H:\\C.mp3"] }];
  assert.deepEqual(together(s), ["H:\\A.mp3", "H:\\B.mp3", "H:\\C.mp3"]);
});

test("search also reads the genre and the year, and signs do not get in the way", () => {
  const rows = [{ path: "H:\\x.mp3", artist: "Martin Garrix & Matisse", title: "Dragon (Don't Stop)", genre: "Big Room", year: "2015" }];
  for (const q of ["garrix matisse", "dont stop", "don't stop", "big room", "garrix - dragon", "2015 dragon", "matisse&garrix"]) assert.equal(filterTracks(rows, { q }).length, 1, q);
  assert.equal(filterTracks(rows, { q: "garrix animals" }).length, 0);
});

test("the best match is on top: the very words first, then words from their beginning, then the rest", () => {
  const rows = [{ path: "1", artist: "A", title: "Heaven Takes You Home, me" }, { path: "2", artist: "B", title: "Overtake homeless me" }, { path: "3", artist: "Z", title: "Take Me Home" }, { path: "4", artist: "Take", title: "Home me" }];
  assert.deepEqual(paths(bestFirst(rows, "take me home")), ["3", "1", "4", "2"]);
  assert.equal(bestFirst(rows, " "), rows);
});
