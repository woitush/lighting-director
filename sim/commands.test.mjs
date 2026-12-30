import { test } from "node:test";
import assert from "node:assert/strict";
import { inTurn, newestOnly, holding, outbox, barOf, stillLit, backToShow, pressDoes, letsGo } from "./commands.js";

const wait = ms => new Promise(done => setTimeout(done, ms));
// Waits for the thing itself, not for a time in which a busy computer may not manage it.
const until = async (ready, ms = 5000) => { for (const end = Date.now() + ms; !ready() && Date.now() < end;) await wait(1); };
// A program that answers when told to: `sent` is what reached it, answer() lets the oldest waiting request through.
function program(auto = false) {
  const sent = [], open = [];
  const send = what => { sent.push(what); return auto || what === "keepalive" ? Promise.resolve({ ok: true }) : new Promise(done => open.push(done)); };
  return { send, sent, answer: async (a = { ok: true }) => { open.shift()(a); await wait(1); } };
}

test("commands go one after another, also past one that failed", async () => {
  const turn = inTurn(), done = [];
  const slow = turn(async () => { await wait(10); done.push("a"); throw new Error("nie"); });
  turn(async () => { done.push("b"); });
  await assert.rejects(slow);
  await turn.idle();
  assert.deepEqual(done, ["a", "b"]);
});

test("an answer overtaken by a later one is not shown", () => {
  const ask = newestOnly(), first = ask(), second = ask();
  assert.equal(second(), true);
  assert.equal(first(), false);
  const third = ask(), fourth = ask();
  assert.equal(third(), true);                     // in order: both count
  assert.equal(fourth(), true);
});

test("press, let go and press again before the first answer: one clock, and none after you let go", async t => {
  const p = program(), b = holding(p.send, { every: 5 }), kept = () => p.sent.filter(x => x === "keepalive").length;
  t.after(() => b.stop());                         // a clock left on would keep a failed test from ever ending
  b.start(); await wait(1); b.stop(); b.start(); await wait(1);
  assert.deepEqual(p.sent, ["press"]);             // the release waits for its press, the second press for the release
  await p.answer(); assert.deepEqual(p.sent, ["press", "release"]);
  await p.answer(); assert.deepEqual(p.sent, ["press", "release", "press"]);
  await p.answer(); await until(() => kept() >= 2);
  assert.ok(kept() >= 2);
  b.stop(); await wait(1);
  assert.equal(p.sent.at(-1), "release");
  const n = p.sent.length; await p.answer(); await wait(25);
  assert.equal(p.sent.length, n);
});

test("a press whose turn comes after you let go is never sent", async () => {
  const p = program(), b = holding(p.send);
  b.start(); await wait(1); b.stop(); b.start(); b.stop();
  await p.answer(); await p.answer();
  assert.deepEqual(p.sent, ["press", "release"]);
});

test("a refused press says why once, holds nothing and leaves the next one free", async () => {
  const p = program(), why = [], b = holding(p.send, { every: 5, refused: a => why.push(a.reason) });
  b.start(); await wait(1); await p.answer({ ok: false, reason: "przerwa jeszcze 4 s" });
  assert.deepEqual(why, ["przerwa jeszcze 4 s"]); assert.equal(b.held(), false);
  await wait(15); assert.deepEqual(p.sent, ["press"]);
  b.stop(); b.start(); await wait(1); assert.deepEqual(p.sent, ["press", "press"]);
});

test("a recording the program did not answer is kept and sent again as it was, once", async () => {
  const got = []; let up = false;
  const box = outbox(async one => { got.push(one); return up; });
  box.add({ moves: 1 }); box.add({ moves: 2 });
  assert.equal(await box.flush(), false); assert.equal(box.size(), 2);
  up = true;
  await Promise.all([box.flush(), box.flush()]);
  assert.deepEqual(got, [{ moves: 1 }, { moves: 1 }, { moves: 2 }]); assert.equal(box.size(), 0);
});

test("a recording the program refused is not sent again, and is told apart from a kept one", async () => {
  const box = outbox(async one => one.bad ? "refused" : true);
  box.add({ bad: true }); box.add({ bad: false });
  assert.equal(await box.flush(), "refused"); assert.equal(box.size(), 0);      // both answered, one of them is lost
  box.add({ bad: false }); assert.equal(await box.flush(), true);               // the next one is about itself only
});

test("on a pause the place in the track stands still, though the clock of the looks goes on", () => {
  const grid = { bpm: 120, first_beat: 0 };
  assert.equal(barOf({ t: 40, playing: false, looks_bar: 62 }, grid), 21);
  assert.equal(barOf({ t: 40, playing: false, looks_bar: 63 }, grid), 21);
  assert.equal(barOf({ t: 40, playing: true, looks_bar: 26 }, grid), 26);
  assert.equal(barOf({ t: 40, playing: false, looks_bar: 62 }, null), 62);
});

test("back to the show: what still lights is named", () => {
  const status = { holds: { fog: { on: true }, flash: { on: false } } }, looks = { active: [{ name: "Laser zielony" }, { name: "Gwiazdy", hidden: true }] };
  assert.equal(backToShow(stillLit(status, looks, { fog: "dym" })), "Wróciło do pokazu. Dalej działa: dym, Laser zielony.");
  assert.equal(backToShow(stillLit({ holds: {} }, { active: [] }, {})), "Wszystko wróciło do pokazu.");
});

test("a button that is switched on goes out at a press, in both ways of working", () => {
  assert.equal(pressDoes({ on: true, latched: true }, "hold"), "release");
  assert.equal(pressDoes({ on: true, latched: true }, "click"), "release");
  assert.equal(pressDoes({ on: false, latched: false }, "click"), "latch");
  assert.equal(pressDoes({ on: true, latched: false }, "hold"), "hold");
  assert.equal(pressDoes(undefined, "hold"), "hold");
});

test("what letting go of everything takes off, in words", () => {
  const holds = { blackout: { on: true }, fog: { on: false } };
  assert.deepEqual(letsGo({ holds, quiet: true, muted: ["pars"], palette: "Ice Blue", master: 1 }, { autoloop: { by_you: true } }, { blackout: "blackout" }),
    ["blackout", "cisza", "wyciszenia", "loop", "kolory"]);
  assert.deepEqual(letsGo({ holds: {}, muted: ["lasers"], master: 1 }, { autoloop: { on: true, by_you: false } }, {}), []);     // lasers stay out, the program's own loops play on
});
