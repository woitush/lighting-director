// The timeline's arithmetic, without the page: what part of the track is in view, zoom and scrolling,
// the time ruler, the parts of the track (sections) and dragging a block. Bars count from 1; a track of
// `bars` bars runs from bar 1 to bar bars + 1. Tested by timeline.test.mjs.

const MIN_SPAN = 0.5;          // the closest zoom: half a bar across the timeline
const QUARTER = 0.25;          // blocks move and trim on quarter bars unless you choose another grid
const MIN_ITEM = 1 / 64;       // the shortest block (the server's MIN_BARS)
const MIN_PIECE = 1 / 16;      // the shortest piece of a recorded slider
const MIN_THUMB = 40;          // px: the slider under the timeline stays easy to grab
const EDGE_PX = 6;             // the grab zone at each end of a block
const STEPS = [0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120];   // seconds between ruler labels
const LABEL_PX = 70;

// ---------------------------------------------------------------- view
export const fullView = bars => ({ from: 1, to: bars + 1 });
export const barToFrac = (view, bar) => (bar - view.from) / (view.to - view.from);
export const fracToBar = (view, frac) => view.from + frac * (view.to - view.from);

const spanOk = (span, bars) => Math.min(Math.max(span, Math.min(MIN_SPAN, bars)), bars);
// Zoomed in, the view may run past the track by half of itself, so its first and last bar can stand in the middle.
export const spare = (span, bars) => Math.min(span / 2, bars - span);
function fit(from, span, bars) {
  span = spanOk(span, bars);
  const pad = spare(span, bars);
  if (from < 1 - pad) from = 1 - pad;
  if (from + span > bars + 1 + pad) from = bars + 1 + pad - span;
  return { from, to: from + span };
}

/** Zoom by factor (< 1 closer) keeping anchorBar where it is on screen. */
export function zoomAt(view, factor, anchorBar, bars) {
  const span = spanOk((view.to - view.from) * factor, bars);
  return fit(anchorBar - barToFrac(view, anchorBar) * span, span, bars);
}

export const pan = (view, deltaBars, bars) => fit(view.from + deltaBars, view.to - view.from, bars);

/** The view with this block in its middle, a third of it wide (the whole track when that is too much). */
export function centred(item, bars) {
  const span = spanOk((item.end - item.start) * 3, bars);
  return fit((item.start + item.end) / 2 - span / 2, span, bars);
}

// The slider under the timeline. Its thumb is as wide as the part of the track in view, but never too thin to grab.
/** Where the thumb stands on a slider `widthPx` wide: {left, width} in px. */
export function barThumb(view, bars, widthPx) {
  const span = view.to - view.from, pad = spare(span, bars), room = bars + 2 * pad - span;
  const width = Math.min(widthPx, Math.max(MIN_THUMB, widthPx * span / (bars + 2 * pad)));
  return { left: room > 1e-9 ? (view.from - 1 + pad) / room * (widthPx - width) : 0, width };
}
/** The view when the thumb's left edge is put at `leftPx`. */
export function thumbPan(view, leftPx, bars, widthPx) {
  const span = view.to - view.from, pad = spare(span, bars), free = widthPx - barThumb(view, bars, widthPx).width;
  return free > 0 ? fit(1 - pad + Math.min(1, Math.max(0, leftPx / free)) * (bars + 2 * pad - span), span, bars) : view;
}

/** The step of the thin grid lines: the chosen grid, or coarser until 12 px fit between lines; null: none (far out, or
 *  no grid chosen). */
export function fineGrid(step, pxPerBar) {
  if (!step || pxPerBar < 60) return null;
  while (step < 1 && step * pxPerBar < 12) step *= 2;
  return step < 1 ? step : null;
}

/** The nearest multiple of step counted from bar 1. */
export const snap = (bar, step) => 1 + Math.round((bar - 1) / step) * step;

// ---------------------------------------------------------------- time
export const barToSec = (grid, bar) => grid.first_beat + (bar - 1) * 240 / grid.bpm;
export const secToBar = (grid, sec) => 1 + (sec - grid.first_beat) * grid.bpm / 240;
const mss = sec => `${Math.floor(sec / 60)}:${String(Math.floor(sec % 60)).padStart(2, "0")}`;
/** A time to read, in whole seconds (1:25). */
export const fmtShort = sec => mss(Math.round(sec));
/** The bar that starts nearest to this second, inside the track (what you mean by typing 1:25). */
export const barNear = (grid, sec, bars) => Math.max(1, Math.min(bars, Math.round(secToBar(grid, sec))));
const tenths = sec => { const d = Math.round(sec * 10); return `${mss(Math.floor(d / 10))}.${d % 10}`; };

/** Ruler labels in m:ss, as many seconds apart as fit (at least LABEL_PX between labels). */
export function timeTicks(view, grid, widthPx) {
  const a = barToSec(grid, view.from), b = barToSec(grid, view.to);
  const perSec = widthPx / (b - a);
  const step = STEPS.find(s => s * perSec >= LABEL_PX) || STEPS.at(-1);
  const ticks = [];
  for (let k = Math.max(0, Math.ceil(a / step - 1e-9)); k * step <= b + 1e-9; k++)
    ticks.push({ bar: secToBar(grid, k * step), sec: k * step, label: step < 1 ? tenths(k * step) : mss(k * step) });
  return ticks;
}

// ---------------------------------------------------------------- parts of the track
const copy = sections => sections.map(s => ({ ...s }));

/** Move the boundary between part i-1 and part i; both keep at least one bar. */
export function moveBoundary(sections, i, bar, step = 1) {
  const out = copy(sections);
  const lo = out[i - 1].start_bar + 1, hi = out[i].end_bar - 1;
  const at = Math.min(Math.max(snap(bar, step), lo), hi);
  out[i - 1].end_bar = at; out[i].start_bar = at;
  return out;
}

export function splitAt(sections, bar) {
  const at = snap(bar, 1);
  const i = sections.findIndex(s => at > s.start_bar && at < s.end_bar);
  if (i < 0) return { error: "Tu jest granica części albo koniec utworu: podziel o takt dalej." };
  const out = copy(sections);
  out.splice(i + 1, 0, { ...out[i], start_bar: at });
  out[i].end_bar = at;
  return { sections: out };
}

export function mergeNext(sections, i) {
  if (i < 0 || i >= sections.length - 1) return null;
  const out = copy(sections);
  out[i].end_bar = out[i + 1].end_bar;
  out.splice(i + 1, 1);
  return out;
}

export function setKind(sections, i, kind) {
  const out = copy(sections);
  out[i].kind = kind;
  return out;
}

/** Without part i: the part before it (for the first one: the next) takes its place. */
export function removeAt(sections, i) {
  if (sections.length < 2 || !sections[i]) return null;
  const out = copy(sections);
  if (i > 0) out[i - 1].end_bar = out[i].end_bar; else out[1].start_bar = out[0].start_bar;
  out.splice(i, 1);
  return out;
}

/** Part i begins at this bar; null when that is not between its neighbours. */
export function startAt(sections, i, bar) {
  if (i < 1 || !(bar > sections[i - 1].start_bar && bar < sections[i].end_bar)) return null;
  const out = copy(sections);
  out[i].start_bar = out[i - 1].end_bar = bar;
  return out;
}

export const toPost = sections => sections.map(s => ({ kind: s.kind, start_bar: Math.round(s.start_bar), end_bar: Math.round(s.end_bar) }));

// ---------------------------------------------------------------- dragging a block
/** A block after dragging: "move" keeps its length, "start"/"end" trim one edge (at least 1/64 of a bar).
 *  The drag moves by whole steps of the grid, so a block recorded off the grid keeps its offset and a twitch
 *  of the mouse changes nothing. */
export function dragItem(item, mode, deltaBars, bars, step = QUARTER) {
  if (!step) {                                       // snapped or held with Shift: exactly there
    const r = dragItem(item, mode, deltaBars, bars, 1e-6);
    return { start: +r.start.toFixed(6), end: +r.end.toFixed(6) };
  }
  let { start, end } = item;
  const left = mode === "move" ? Infinity : end - start + (mode === "end" ? deltaBars : -deltaBars);
  if (step >= MIN_ITEM && left < step) {                                 // thinner than the grid: its halves, down to the shortest block
    let len = step;
    while (len / 2 >= MIN_ITEM && Math.abs(len / 2 - left) < Math.abs(len - left)) len /= 2;
    return mode === "end" ? { start, end: Math.min(start + len, bars + 1) } : { start: Math.max(end - len, 1), end };
  }
  const d = Math.round(deltaBars / step) * step;
  if (d === 0) return { start, end };
  if (mode === "move") {
    const len = end - start;
    start = Math.min(Math.max(start + d, 1), bars + 1 - len);
    return { start, end: start + len };
  }
  if (mode === "end") end = Math.min(Math.max(end + d, start + MIN_ITEM), bars + 1);
  else start = Math.max(Math.min(start + d, end - MIN_ITEM), 1);
  return { start, end };
}

// ---------------------------------------------------------------- "Jasność" blocks
const LEVEL_PAD = 9;           // room for the diamonds above 100 % and under 0 %
/** The brightness (0..1) at a height inside a block, in steps of 5 % (fine: 1 %). */
export function levelAt(yPx, heightPx, fine = false) {
  const step = fine ? 0.01 : 0.05, raw = 1 - (yPx - LEVEL_PAD) / Math.max(1, heightPx - 2 * LEVEL_PAD);
  return +(Math.round(Math.min(1, Math.max(0, raw)) / step) * step).toFixed(2);
}

/** A new block drawn from bar a to bar b (either way), inside the track, at least one step of the grid. */
export function drawnSpan(a, b, bars, least = QUARTER) {
  const start = Math.min(Math.max(Math.min(a, b), 1), bars + 1 - least);
  return { start, end: Math.min(Math.max(Math.max(a, b), start + least), bars + 1) };
}

/** A recorded slider, [[bar, level 0..1], ...], as a few straight pieces {start, end, from, to}: the hand's small
 *  shaking is smoothed (`tolerance`), a jump stays a jump, and pieces at full brightness are left out. */
export function faderParts(points, tolerance = 0.06) {
  if (points.length < 2) return [];
  const keep = new Set([0, points.length - 1]), todo = [[0, points.length - 1]];
  while (todo.length) {
    const [a, b] = todo.pop(), [x0, y0] = points[a], [x1, y1] = points[b];
    let worst = tolerance, at = -1;
    for (let i = a + 1; i < b; i++) {
      const line = x1 > x0 ? y0 + (y1 - y0) * (points[i][0] - x0) / (x1 - x0) : y0, off = Math.abs(points[i][1] - line);
      if (off > worst) { worst = off; at = i; }
    }
    if (at >= 0) { keep.add(at); todo.push([a, at], [at, b]); }
  }
  const tidy = v => v > 0.985 ? 1 : v < 0.015 ? 0 : +v.toFixed(2), bar = v => +v.toFixed(4);
  const p = [...keep].sort((a, b) => a - b).map(i => points[i]), out = [];
  for (let i = 1; i < p.length; i++) {
    const start = bar(p[i - 1][0]), end = bar(p[i][0]);
    if (end - start < MIN_PIECE) { if (out.length && i < p.length - 1) out.at(-1).end = end; continue; }   // a jump
    out.push({ start, end, from: tidy(p[i - 1][1]), to: tidy(p[i][1]) });
  }
  return out.filter(s => s.from < 1 || s.to < 1);
}

/** The brightness (0..1) the "Jasność" blocks give a group of lamps at a bar: the later start wins, no block = 1. */
export function faderAt(items, group, bar) {
  const it = stackOrder(items.filter(i => i.groups?.includes(group) && i.start <= bar && bar < i.end)).at(-1);
  return it ? it.from + (it.to - it.from) * (bar - it.start) / (it.end - it.start) : 1;
}

/** Where the scissors cut a block clicked at `bar`: on the grid, or on finer halves of it when the grid has no line
 *  inside the block; null: the block is too thin to cut. */
export function cutBar(item, bar, step) {
  const lo = item.start + MIN_ITEM, hi = item.end - MIN_ITEM;
  if (hi < lo - 1e-9) return null;
  for (let s = step; s >= MIN_ITEM; s /= 2) { const at = snap(bar, s); if (at >= lo - 1e-9 && at <= hi + 1e-9) return at; }
  return +Math.min(hi, Math.max(lo, bar)).toFixed(6);
}

/** Which part of a block the pointer holds: its left edge, right edge or the middle (narrow blocks: middle). */
export function edgeAt(xPx, leftPx, widthPx) {
  if (widthPx < 3 * EDGE_PX) return "move";
  if (xPx - leftPx <= EDGE_PX) return "start";
  if (leftPx + widthPx - xPx <= EDGE_PX) return "end";
  return "move";
}

/** Blocks of one lane in the order the lights apply them: a later start wins, and of two with the same start the
 *  later recorded (higher id). Drawn in this order, the block on top is the one that lights. */
export function stackOrder(items) {
  const last = i => (i.lamps === "*" ? 1 : 0);               // a blackout applies after everything (like the engine)
  return [...items].sort((a, b) => last(a) - last(b) || a.start - b.start || a.id - b.id);
}

/** Does block `top` hide all of block `under`'s lamps? `lamps`: the lamps a block works on ("*" = all: blackout);
 *  missing = same lamps as every other block of the lane. */
function hides(top, under) {
  if (top.lamps === "*" || top.lamps === undefined || under.lamps === undefined) return true;
  if (under.lamps === "*") return false;
  const set = new Set(top.lamps);
  return under.lamps.length > 0 && under.lamps.every(k => set.has(k));
}

/** What later blocks of the same lane hide of each block: [{id, from, to}], one entry per hidden stretch (merged).
 *  Those stretches do not light; the timeline hatches them. */
export function coveredParts(items) {
  const order = stackOrder(items), out = [];
  order.forEach((it, k) => {
    const spans = order.slice(k + 1)
      .filter(o => hides(o, it))
      .map(o => [Math.max(it.start, o.start), Math.min(it.end, o.end)])
      .filter(([a, b]) => b > a)
      .sort((p, q) => p[0] - q[0]);
    let cur = null;
    for (const [a, b] of spans) {
      if (cur && a <= cur.to) cur.to = Math.max(cur.to, b);
      else { cur = { id: it.id, from: a, to: b }; out.push(cur); }
    }
  });
  return out;
}

/** Blocks of one lane that play at the same time on different lamps, side by side: id -> {row, rows}. Blocks that share
 *  a lamp stay on one row, over each other. `groups`: the lamps of a block. */
export function sideBySide(items) {
  const order = [...items].sort((a, b) => a.start - b.start || a.id - b.id), out = new Map();
  const meet = (a, b) => a.start < b.end && b.start < a.end, share = (a, b) => a.groups.some(g => b.groups.includes(g));
  for (const it of order) {
    const near = order.filter(o => out.has(o.id) && meet(o, it)), over = near.filter(o => share(o, it));
    let row = over.length ? out.get(over.at(-1).id).row : 0;
    if (!over.length) while (near.some(o => out.get(o.id).row === row)) row++;
    out.set(it.id, { row, rows: 1 });
  }
  for (const seen = new Set(), all = order; seen.size < all.length;) {          // blocks linked by meeting share the number of rows
    const chain = [all.find(o => !seen.has(o.id))]; seen.add(chain[0].id);
    for (const it of chain) for (const o of all) if (!seen.has(o.id) && meet(o, it)) { seen.add(o.id); chain.push(o); }
    const rows = 1 + Math.max(...chain.map(o => out.get(o.id).row));
    for (const it of chain) out.get(it.id).rows = rows;
  }
  return out;
}

/** Seconds as mm:ss.mmm (01:32.418), to the millisecond. */
export function fmtTime(sec) {
  const sign = sec < 0 ? "-" : "", ms = Math.round(Math.abs(sec) * 1000);
  const m = Math.floor(ms / 60000), s = Math.floor(ms / 1000) % 60, r = ms % 1000;
  return `${sign}${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}.${String(r).padStart(3, "0")}`;
}

/** What you type into a time field: "01:32.418", "1:32,418", "92.418" or "92" -> seconds; null if it is not a time. */
export function parseTime(text) {
  const t = String(text).trim().replace(",", ".");
  const m = /^(?:(\d+):)?(\d+(?:\.\d*)?)$/.exec(t);
  if (!m) return null;
  const sec = +m[2];
  if (m[1] !== undefined && sec >= 60) return null;
  return Math.round(((m[1] ? +m[1] * 60 : 0) + sec) * 1000) / 1000;
}

/** Snapping: the dragged edges (bars before the drag), moved by `delta`, look for a whole bar or one of `targets`
 *  within `reach` bars. The closest one wins: {delta to land exactly on it, at}; none: null. */
export function snapDelta(edges, delta, targets, reach) {
  let best = null;
  for (const e of edges) for (const t of [Math.round(e + delta), ...targets]) {
    const far = Math.abs(t - e - delta);
    if (far <= reach + 1e-9 && (!best || far < best.far - 1e-9)) best = { far, delta: +(t - e).toFixed(6), at: t };
  }
  return best && { delta: best.delta, at: best.at };
}

/** A style block after dragging: whole bars, and an edge within `reach` bars of a target (the edge of a part or of
 *  another style block) goes there. At least one bar, inside bars 1 .. bars + 1. */
export function dragStyleBlock(block, mode, delta, bars, targets = [], reach = 0) {
  const near = bar => targets.filter(t => Math.abs(t - bar) <= reach).sort((a, b) => Math.abs(a - bar) - Math.abs(b - bar))[0];
  const land = bar => near(bar) ?? Math.round(bar), clamp = (v, lo, hi) => Math.min(Math.max(v, lo), hi);
  const { start, end } = block, len = end - start;
  if (mode === "start") return { start: clamp(land(start + delta), 1, end - 1), end };
  if (mode === "end") return { start, end: clamp(land(end + delta), start + 1, bars + 1) };
  const byEnd = near(start + delta) === undefined && near(end + delta) !== undefined;
  const at = clamp(byEnd ? near(end + delta) - len : land(start + delta), 1, bars + 1 - len);
  return { start: at, end: at + len };
}

/** The stretches of the track no style block covers. */
export function styleGaps(blocks, bars) {
  const out = []; let at = 1;
  for (const b of [...blocks].sort((x, y) => x.start_bar - y.start_bar)) { if (b.start_bar > at) out.push({ start: at, end: b.start_bar }); at = b.end_bar; }
  if (at < bars + 1) out.push({ start: at, end: bars + 1 });
  return out;
}

/** How far several blocks move together: `delta` bars (in whole quarters; step 0: exactly), none past the track's ends. */
export function groupShift(items, delta, bars, step = QUARTER) {
  const d = step ? Math.round(delta / step) * step : delta;
  const lo = 1 - Math.min(...items.map(i => i.start)), hi = bars + 1 - Math.max(...items.map(i => i.end));
  return +Math.min(Math.max(d, lo), Math.max(hi, 0)).toFixed(6);
}

/** A block moved by `delta` bars keeping its length, kept inside bars 1 .. bars + 1. */
export function nudge(item, delta, bars) {
  const len = item.end - item.start;
  const start = Math.min(Math.max(item.start + delta, 1), bars + 1 - len);
  return { start: +start.toFixed(6), end: +(start + len).toFixed(6) };
}

// ---------------------------------------------------------------- the strength curve of a block: [[x 0..1, level 0..1], ...]
export function curveAt(points, x) {
  let before = points[0];
  for (const p of points) {
    if (p[0] > x) return p[0] === before[0] ? p[1] : before[1] + (p[1] - before[1]) * Math.max(0, (x - before[0]) / (p[0] - before[0]));
    before = p;
  }
  return before[1];
}
const unit = v => Math.min(1, Math.max(0, v)), round3 = v => Math.round(v * 1000) / 1000;
/** Point i moved there; it stays between its neighbours, the first and the last keep their ends. */
export function curveMove(points, i, x, y) {
  const last = points.length - 1, at = i === 0 ? 0 : i === last ? 1 : Math.min(points[i + 1][0], Math.max(points[i - 1][0], unit(x)));
  return points.map((p, n) => n === i ? [round3(at), round3(unit(y))] : [...p]);
}
/** A new point there: {points, i}. */
export function curveAdd(points, x, y) {
  let i = points.findIndex(p => p[0] > x);
  if (i < 1) i = points.length - 1;
  return { points: [...points.slice(0, i), [round3(unit(x)), round3(unit(y))], ...points.slice(i)].map(p => [...p]), i };
}
export const curveDrop = (points, i) => i > 0 && i < points.length - 1 ? points.filter((_, n) => n !== i) : points;
