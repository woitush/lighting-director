import { test } from "node:test";
import assert from "node:assert/strict";
import { dragStyleBlock, styleGaps, fullView, barToFrac, fracToBar, zoomAt, pan, snap, timeTicks, secToBar, barToSec,
         moveBoundary, splitAt, mergeNext, setKind, toPost, dragItem, edgeAt, coveredParts, stackOrder, levelAt, drawnSpan, fmtTime, parseTime, nudge, groupShift, snapDelta, faderParts, faderAt, centred, barThumb, thumbPan, fineGrid, cutBar, sideBySide, removeAt, startAt, curveAt, curveMove, curveAdd, curveDrop } from "./timeline.js";

const near = (a, b, eps = 1e-9) => assert.ok(Math.abs(a - b) <= eps, `${a} ≉ ${b}`);
const ZABAWA = { first_beat: 16.05, bpm: 150 };
const SECS = () => [["intro", 1, 17], ["groove", 17, 33], ["break", 33, 57], ["build", 57, 65], ["drop", 65, 81], ["outro", 81, 100]]
  .map(([kind, start_bar, end_bar]) => ({ kind, start_bar, end_bar }));
const spans = list => list.map(s => [s.kind, s.start_bar, s.end_bar]);

// ---- task 1: view, zoom, ticks
test("barToFrac/fracToBar round-trip", () => {
  const v = { from: 9, to: 25 };
  near(barToFrac(v, 17), 0.5);
  near(fracToBar(v, 0.5), 17);
});

test("zoomAt keeps the anchor", () => {
  const v = fullView(99), z = zoomAt(v, 0.5, 50, 99);
  near(z.to - z.from, 49.5);
  near(barToFrac(z, 50), barToFrac(v, 50));
});

test("zoomAt clamps", () => {
  const tight = zoomAt(fullView(99), 0.001, 50, 99);
  near(tight.to - tight.from, 0.5);                            // half a bar across the timeline
  assert.deepEqual(zoomAt({ from: 40, to: 60 }, 100, 50, 99), fullView(99));
  const left = zoomAt({ from: 1, to: 50 }, 0.5, 2, 99);
  assert.ok(left.from >= 1);
});

test("pan clamps", () => {
  assert.deepEqual(pan({ from: 90, to: 98 }, 50, 99), { from: 96, to: 104 });     // the track's end stops in the middle
  assert.deepEqual(pan({ from: 3, to: 11 }, -50, 99), { from: -3, to: 5 });       // and so does its beginning
  assert.deepEqual(pan(fullView(99), -10, 99), fullView(99));                     // the whole track never moves
  assert.deepEqual(pan({ from: 1, to: 97 }, -50, 99), { from: -2, to: 94 });      // nearly the whole: hardly at all
});

test("snap", () => {
  near(snap(17.37, 0.25), 17.25);
  near(snap(17.9, 1), 18);
  near(snap(18.9, 4), 17);
});

test("bar and second of the beat grid", () => {
  near(barToSec(ZABAWA, 1), 16.05);
  near(secToBar(ZABAWA, barToSec(ZABAWA, 49.5)), 49.5);
});

test("timeTicks picks a readable step", () => {
  const full = timeTicks(fullView(99), ZABAWA, 1600);
  near(full[1].sec - full[0].sec, 10);
  assert.equal(full[0].label, "0:20");
  for (let i = 1; i < full.length; i++)
    assert.ok((barToFrac(fullView(99), full[i].bar) - barToFrac(fullView(99), full[i - 1].bar)) * 1600 >= 70);
  const close = timeTicks({ from: 65, to: 69 }, ZABAWA, 1600);
  near(close[1].sec - close[0].sec, 0.5);
  assert.ok(close.every(t => t.bar >= 65 && t.bar <= 69));
});

// ---- task 2: parts of the track
test("moveBoundary moves both neighbours", () => {
  const before = SECS(), after = moveBoundary(before, 4, 61.4);
  assert.deepEqual(spans(after).slice(3, 5), [["build", 57, 61], ["drop", 61, 81]]);
  assert.deepEqual(spans(before), spans(SECS()));                      // the input is untouched
});

test("moveBoundary clamps", () => {
  assert.deepEqual(spans(moveBoundary(SECS(), 4, 50)).slice(3, 5), [["build", 57, 58], ["drop", 58, 81]]);
  assert.deepEqual(spans(moveBoundary(SECS(), 4, 90)).slice(3, 5), [["build", 57, 80], ["drop", 80, 81]]);
  assert.equal(moveBoundary(SECS(), 4, 62, 4)[4].start_bar, 61);
});

test("splitAt", () => {
  const { sections } = splitAt(SECS(), 73.6);
  assert.deepEqual(spans(sections).slice(4, 6), [["drop", 65, 74], ["drop", 74, 81]]);
});

test("splitAt refuses", () => {
  for (const bar of [65.2, 80.5]) {
    const out = splitAt(SECS(), bar);
    assert.ok(out.error && !out.sections, `split at ${bar}`);
  }
});

test("mergeNext", () => {
  const merged = mergeNext(SECS(), 2);
  assert.deepEqual(spans(merged).slice(2, 4), [["break", 33, 65], ["drop", 65, 81]]);
  assert.equal(merged.length, 5);
  assert.equal(mergeNext(SECS(), 5), null);
});

test("setKind and toPost", () => {
  const list = setKind(SECS(), 0, "groove");
  assert.equal(list[0].kind, "groove");
  const post = toPost(moveBoundary(SECS(), 4, 61.4));
  assert.ok(post.every(s => Number.isInteger(s.start_bar) && Number.isInteger(s.end_bar)));
  assert.equal(post.at(-1).end_bar, 100);
});

// ---- task 3: dragging a block
test("dragItem moves on quarters", () => {
  assert.deepEqual(dragItem({ start: 40, end: 44 }, "move", 1.37, 99), { start: 41.25, end: 45.25 });
});

test("dragItem keeps a block off the quarter grid where it was", () => {
  const it = { start: 40.125, end: 40.625 };
  assert.deepEqual(dragItem(it, "move", 0.01, 99), it);                 // a twitch of the mouse moves nothing
  assert.deepEqual(dragItem(it, "move", 0.3, 99), { start: 40.375, end: 40.875 });   // moves by quarters
  assert.deepEqual(dragItem(it, "end", 0.01, 99), it);
});

test("dragItem trims", () => {
  const it = { start: 40, end: 44 };
  assert.deepEqual(dragItem(it, "end", -10, 99), { start: 40, end: 40 + 1 / 64 });
  assert.deepEqual(dragItem(it, "start", 3.6, 99), { start: 43.5, end: 44 });
  assert.deepEqual(dragItem(it, "start", -50, 99), { start: 1, end: 44 });
  assert.deepEqual(dragItem(it, "move", 200, 99), { start: 96, end: 100 });
});

test("edgeAt", () => {
  assert.equal(edgeAt(103, 100, 80), "start");
  assert.equal(edgeAt(178, 100, 80), "end");
  assert.equal(edgeAt(140, 100, 80), "move");
  assert.equal(edgeAt(101, 100, 12), "move");
});

test("coveredParts: what a later block hides of an earlier one, like the lights do", () => {
  const items = [
    { id: 1, start: 6, end: 11 },        // moved left over its neighbours
    { id: 2, start: 6.25, end: 6.5 },
    { id: 3, start: 6.5, end: 9 },
    { id: 4, start: 12, end: 13 },       // touches nothing
    { id: 5, start: 13, end: 13.06 }, { id: 6, start: 13, end: 13.06 },   // two in the same place: the later one wins
  ];
  assert.deepEqual(coveredParts(items), [
    { id: 1, from: 6.25, to: 9 },
    { id: 5, from: 13, to: 13.06 },
  ]);
  assert.deepEqual(coveredParts([{ id: 1, start: 1, end: 2 }, { id: 2, start: 2, end: 3 }]), []);   // touching is not covering
});

test("coveredParts: only what the lights really hide (same lamps; blackout always on top)", () => {
  const cob = ["cob_1", "cob_2"], pars = ["p1", "p2"];
  // a COB flash under white PARs: different lamps, both light
  assert.deepEqual(coveredParts([{ id: 1, start: 41, end: 43, lamps: cob }, { id: 2, start: 42, end: 44, lamps: pars }]), []);
  // strobo on PARs and COBs over the COB flash: hidden
  assert.deepEqual(coveredParts([{ id: 1, start: 41, end: 43, lamps: cob }, { id: 2, start: 42, end: 44, lamps: [...cob, ...pars] }]),
                   [{ id: 1, from: 42, to: 43 }]);
  // part of the lamps only: the earlier block still lights on the rest, so it is not hatched
  assert.deepEqual(coveredParts([{ id: 1, start: 1, end: 5, lamps: [...cob, ...pars] }, { id: 2, start: 2, end: 3, lamps: cob }]), []);
  // a flash that starts inside a blackout does not light; the blackout is never hidden
  assert.deepEqual(coveredParts([{ id: 1, start: 51, end: 55, lamps: "*" }, { id: 2, start: 52, end: 53, lamps: cob }]),
                   [{ id: 2, from: 52, to: 53 }]);
  assert.deepEqual(stackOrder([{ id: 1, start: 51, lamps: "*" }, { id: 2, start: 52, lamps: cob }]).map(i => i.id), [2, 1]);
});

test("stackOrder: later start on top, as in the light", () => {
  const items = [{ id: 9, start: 4 }, { id: 2, start: 1 }, { id: 5, start: 4 }];
  assert.deepEqual(stackOrder(items).map(i => i.id), [2, 5, 9]);
});

test("fmtTime: mm:ss.mmm to the millisecond", () => {
  assert.equal(fmtTime(92.418), "01:32.418");
  assert.equal(fmtTime(0), "00:00.000");
  assert.equal(fmtTime(59.9996), "01:00.000");         // rounding carries into the minute
  assert.equal(fmtTime(605.25), "10:05.250");
  assert.equal(fmtTime(-0.25), "-00:00.250");
});

test("parseTime: what you type into a time field", () => {
  assert.equal(parseTime("01:32.418"), 92.418);
  assert.equal(parseTime("1:32,418"), 92.418);
  assert.equal(parseTime(" 92.418 "), 92.418);
  assert.equal(parseTime("92"), 92);
  assert.equal(parseTime("1:05"), 65);
  for (const bad of ["", "abc", "1:75", "1:2:3", "-5", "1:-2"]) assert.equal(parseTime(bad), null, bad);
});

test("nudge: a block moves keeping its length, inside the track", () => {
  assert.deepEqual(nudge({ start: 10, end: 12 }, 0.0625, 99), { start: 10.0625, end: 12.0625 });
  assert.deepEqual(nudge({ start: 1.03, end: 2 }, -0.25, 99), { start: 1, end: 1.97 });
  assert.deepEqual(nudge({ start: 98, end: 100 }, 0.5, 99), { start: 98, end: 100 });
});

test("levelAt: brightness at a height inside a block, in 5 % steps, 1 % with Shift", () => {
  assert.equal(levelAt(9, 58), 1); assert.equal(levelAt(49, 58), 0);
  assert.equal(levelAt(-50, 58), 1); assert.equal(levelAt(500, 58), 0);
  assert.equal(levelAt(29, 58), 0.5); assert.equal(levelAt(29.8, 58), 0.5);
  assert.equal(levelAt(30.2, 58, true), 0.47);
});

test("drawnSpan: a block drawn either way, inside the track, at least a quarter of a bar", () => {
  assert.deepEqual(drawnSpan(10, 14, 99), { start: 10, end: 14 });
  assert.deepEqual(drawnSpan(14, 10, 99), { start: 10, end: 14 });
  assert.deepEqual(drawnSpan(10, 10, 99), { start: 10, end: 10.25 });
  assert.deepEqual(drawnSpan(100, 100, 99), { start: 99.75, end: 100 });
  assert.deepEqual(drawnSpan(-3, 4, 99), { start: 1, end: 4 });
});

test("groupShift: several blocks move together by quarter bars and stop at the ends of the track", () => {
  const items = [{ start: 5, end: 6 }, { start: 9.5, end: 13 }];
  assert.equal(groupShift(items, 2.1, 32), 2);
  assert.equal(groupShift(items, 0.1, 32), 0);
  assert.equal(groupShift(items, -10, 32), -4);
  assert.equal(groupShift(items, 100, 32), 20);
  assert.equal(groupShift(items, 0.0625, 32, 0), 0.0625);          // the arrows: finer than a quarter
  assert.equal(groupShift([{ start: 1.3, end: 2 }], -1, 32), -0.3);
});

test("snapDelta: the nearest bar line or block edge within reach pulls the dragged edge exactly onto it", () => {
  assert.deepEqual(snapDelta([33.02, 37.02], 7.9, [], 0.2), { delta: 7.98, at: 41 });
  assert.deepEqual(snapDelta([33, 35.5], 4.45, [40], 0.1), { delta: 4.5, at: 40 });       // its end meets another block
  assert.deepEqual(snapDelta([33], 4.4, [37.5, 37.33], 0.2), { delta: 4.33, at: 37.33 });   // the nearest of several
  assert.equal(snapDelta([33.5], 4, [], 0.2), null);
});
test("dragItem without steps lands exactly where it is told", () => {
  assert.deepEqual(dragItem({ start: 33.02, end: 37.02 }, "move", 7.98, 99, 0), { start: 41, end: 45 });
  assert.deepEqual(dragItem({ start: 33, end: 37 }, "end", 0.123, 99, 0), { start: 33, end: 37.123 });
  assert.deepEqual(dragItem({ start: 33, end: 37 }, "start", 9, 99, 0), { start: 37 - 1 / 64, end: 37 });
});

test("faderParts: a recorded slider becomes a few straight pieces", () => {
  const ramp = Array.from({ length: 101 }, (_, i) => [33 + i * 0.04, 1 - i * 0.007 + (i % 2) * 0.004]);
  const parts = faderParts([...ramp, [41, ramp.at(-1)[1]]]);
  assert.equal(parts.length, 2);
  assert.deepEqual(parts.map(p => [p.start, +p.end.toFixed(1), p.from, p.to]), [[33, 37, 1, 0.3], [parts[0].end, 41, 0.3, 0.3]]);
});
test("faderParts: at full there is nothing to keep, a jump stays a jump, pieces touch", () => {
  assert.deepEqual(faderParts([[1, 1], [9, 1]]), []);
  assert.deepEqual(faderParts([[1, 1], [5, 1], [5.01, 0], [9, 0]]), [{ start: 5.01, end: 9, from: 0, to: 0 }]);
  const wave = faderParts(Array.from({ length: 400 }, (_, i) => [1 + i * 0.02, 0.5 + 0.4 * Math.sin(i / 25)]));
  assert.ok(wave.length >= 4 && wave.length < 20);
  for (let i = 1; i < wave.length; i++) assert.equal(wave[i].start, wave[i - 1].end);
  assert.ok(wave.every(p => p.end - p.start >= 1 / 16));
});
test("faderAt: the brightness the show gives a group at a bar, the later block wins", () => {
  const items = [{ start: 1, end: 9, from: 1, to: 0, groups: ["heads", "pars"] }, { start: 5, end: 7, from: 0.2, to: 0.2, groups: ["pars"] }];
  assert.deepEqual(["heads", "pars", "cob"].map(g => faderAt(items, g, 5)), [0.5, 0.2, 1]);
  assert.equal(faderAt(items, "pars", 8), 0.125);
});
test("dragStyleBlock: whole bars, catches the edges of the parts, stays in the track", () => {
  const b = { start: 9, end: 17 }, at = [1, 17, 33, 100];
  assert.deepEqual(dragStyleBlock(b, "end", 14.6, 99, at, 2), { start: 9, end: 33 });         // caught
  assert.deepEqual(dragStyleBlock(b, "end", 10.6, 99, at, 2), { start: 9, end: 28 });         // whole bars
  assert.deepEqual(dragStyleBlock(b, "end", 500, 99, at, 2), { start: 9, end: 100 });
  assert.deepEqual(dragStyleBlock(b, "end", -50, 99, at, 0), { start: 9, end: 10 });          // a bar is left
  assert.deepEqual(dragStyleBlock(b, "start", -50, 99, at, 2), { start: 1, end: 17 });
  assert.deepEqual(dragStyleBlock(b, "start", 50, 99, at, 0), { start: 16, end: 17 });
  assert.deepEqual(dragStyleBlock(b, "move", 7, 99, at, 2), { start: 17, end: 25 });
  assert.deepEqual(dragStyleBlock(b, "move", 14.5, 99, at, 2), { start: 25, end: 33 });       // by its end
  assert.deepEqual(dragStyleBlock(b, "move", 900, 99, at, 0), { start: 92, end: 100 });
});
test("styleGaps: where the style of the whole track plays", () => {
  assert.deepEqual(styleGaps([], 8), [{ start: 1, end: 9 }]);
  assert.deepEqual(styleGaps([{ start_bar: 5, end_bar: 9 }, { start_bar: 1, end_bar: 3 }], 10), [{ start: 3, end: 5 }, { start: 9, end: 11 }]);
  assert.deepEqual(styleGaps([{ start_bar: 1, end_bar: 11 }], 10), []);
});

// ---- the slider under the timeline, the grid, showing a block
test("timeTicks: tenths of a second when very close", () => {
  const t = timeTicks({ from: 65, to: 65.5 }, ZABAWA, 1600);
  assert.ok(t.length >= 4 && t.every(k => /^\d+:\d\d\.\d$/.test(k.label)), JSON.stringify(t));
});
test("dragItem on a finer grid", () => {
  assert.deepEqual(dragItem({ start: 40, end: 41 }, "end", -0.98, 99, 1 / 64), { start: 40, end: 40 + 1 / 64 });
  assert.deepEqual(dragItem({ start: 40, end: 41 }, "move", 0.07, 99, 1 / 32), { start: 40.0625, end: 41.0625 });
});
test("centred: the block in the middle, a third of the view, never closer than half a bar", () => {
  assert.deepEqual(centred({ start: 40, end: 44 }, 99), { from: 36, to: 48 });
  assert.deepEqual(centred({ start: 1, end: 1 + 1 / 64 }, 99), { from: 1 + 1 / 128 - 0.25, to: 1 + 1 / 128 + 0.25 });
  assert.deepEqual(centred({ start: 1, end: 100 }, 99), fullView(99));
});
test("the slider: its thumb shows the view and moves it", () => {
  const full = barThumb(fullView(99), 99, 1000);
  assert.deepEqual(full, { left: 0, width: 1000 });
  for (const v of [{ from: 40, to: 48 }, { from: 40, to: 40.5 }, { from: 1, to: 60 }]) {
    const t = barThumb(v, 99, 1000);
    assert.ok(t.width >= 40 && t.left >= 0 && t.left + t.width <= 1000);
    assert.deepEqual(thumbPan(v, t.left, 99, 1000).from.toFixed(6), v.from.toFixed(6));       // there and back
    const left = thumbPan(v, 0, 99, 1000), right = thumbPan(v, 1000, 99, 1000);
    assert.equal(barThumb(left, 99, 1000).left, 0);
    near(barThumb(right, 99, 1000).left + t.width, 1000, 1e-6);
  }
});
test("fineGrid: the chosen grid is drawn only where its lines have room", () => {
  assert.equal(fineGrid(0.25, 100), 0.25);
  assert.equal(fineGrid(1 / 64, 100), 0.125);          // the finest halving with 12 px between the lines
  assert.equal(fineGrid(1 / 64, 3000), 1 / 64);
  assert.equal(fineGrid(0.25, 17), null);              // the whole track in view: only the bars
  assert.equal(fineGrid(0, 3000), null);               // no grid
});
test("dragItem: thinner than the grid goes by halves, down to 1/64", () => {
  const it = { start: 40, end: 40.25 };
  assert.deepEqual([-0.1, -0.18, -0.22, -0.24, -9].map(d => dragItem(it, "end", d, 99).end - 40), [0.125, 0.0625, 0.03125, 0.015625, 0.015625]);
  assert.deepEqual(dragItem(it, "start", 0.2, 99), { start: 40.1875, end: 40.25 });
  assert.deepEqual(dragItem({ start: 40, end: 40.0625 }, "end", 0.07, 99), { start: 40, end: 40.125 });
});
test("cutBar: on the grid, on its halves inside a thin block, never outside", () => {
  assert.equal(cutBar({ start: 33, end: 37 }, 34.9, 0.25), 35);
  assert.equal(cutBar({ start: 33, end: 33.25 }, 33.1, 0.25), 33.125);
  assert.equal(cutBar({ start: 33, end: 33 + 1 / 64 }, 33, 0.25), null);
  assert.equal(cutBar({ start: 33, end: 37 }, 34.9123, 0), 34.9123);
  assert.equal(cutBar({ start: 33.03, end: 33.07 }, 33.05, 0.25), 33.046875);
});

// ---- "Dom": blocks of different lamps at the same time
test("blocks of different lamps stand side by side, blocks that share a lamp stay over each other", () => {
  const b = (id, start, end, ...groups) => ({ id, start, end, groups });
  const at = items => Object.fromEntries([...sideBySide(items)].map(([id, p]) => [id, `${p.row}/${p.rows}`]));
  assert.deepEqual(at([b(1, 1, 5, "spots"), b(2, 5, 9, "hexa")]), { 1: "0/1", 2: "0/1" });          // one after the other
  assert.deepEqual(at([b(1, 1, 5, "spots"), b(2, 3, 9, "hexa"), b(3, 8, 10, "glide"), b(4, 20, 22, "glide")]), { 1: "0/2", 2: "1/2", 3: "0/2", 4: "0/1" });
  assert.deepEqual(at([b(1, 1, 5, "spots", "hexa"), b(2, 3, 4, "hexa")]), { 1: "0/1", 2: "0/1" });
  assert.deepEqual(at([]), {});
});

test("times to read and to type: whole seconds, and back to the bar they came from", async () => {
  const { fmtShort, barNear, barToSec, parseTime } = await import("./timeline.js");
  assert.equal(fmtShort(85.33), "1:25"); assert.equal(fmtShort(59.7), "1:00");
  for (const grid of [{ bpm: 135, first_beat: 0.04 }, { bpm: 174, first_beat: 1.31 }, { bpm: 90, first_beat: 0 }])
    for (let bar = 1; bar <= 150; bar++) assert.equal(barNear(grid, parseTime(fmtShort(barToSec(grid, bar))), 150), bar);
  assert.equal(barNear({ bpm: 120, first_beat: 0 }, 9999, 100), 100);
});

test("a removed part leaves its place to its neighbour", () => {
  assert.deepEqual(spans(removeAt(SECS(), 1)).slice(0, 2), [["intro", 1, 33], ["break", 33, 57]]);
  assert.deepEqual(spans(removeAt(SECS(), 0))[0], ["groove", 1, 33]);
  assert.equal(removeAt(SECS().slice(0, 1), 0), null);
});

test("a part may begin anywhere between its neighbours", () => {
  assert.deepEqual(spans(startAt(SECS(), 2, 40)).slice(1, 3), [["groove", 17, 40], ["break", 40, 57]]);
  for (const [i, bar] of [[0, 5], [2, 17], [2, 57]]) assert.equal(startAt(SECS(), i, bar), null);
});

test("points of a curve: added, moved between their neighbours, dropped but for the ends", () => {
  const flat = [[0, 1], [1, 1]], { points, i } = curveAdd(flat, 0.75, 0.1);
  assert.deepEqual([points, i], [[[0, 1], [0.75, 0.1], [1, 1]], 1]);
  near(curveAt(points, 0.875), 0.55);
  assert.deepEqual(curveMove(points, 0, 0.5, 0.2)[0], [0, 0.2]);
  assert.deepEqual(curveMove(points, 1, 4, -1)[1], [1, 0]);
  assert.deepEqual(curveDrop(points, 1), flat);
  assert.deepEqual(curveDrop(points, 0), points);
});
