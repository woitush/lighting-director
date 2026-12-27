// Lighting Director, Występ: the second screen while playing. Stage on the left (what goes to the lamps,
// also while VirtualDJ pauses), the operator desk on the right. The server enforces every limit (hold times,
// strobe pauses, the fog lock); this page only asks (same endpoints as panel.html) and shows the state it gets back.
import { createScene } from "./scene.js";
import { timeTicks, fmtShort } from "./timeline.js";
import { newestOnly, holding, barOf, stillLit, backToShow } from "./commands.js";

const $ = id => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
const KIND = { intro: "Intro", groove: "Groove", break: "Przerwa", build: "Build", drop: "Drop", outro: "Outro" };
const MODE_TEXT = { auto: "gra sam automat", hybrid: "automat razem z twoimi klockami", manual: "grają tylko twoje klocki" };
const TARGET_LABEL = { console: "Konsola", centre: "Środek", left: "Lewo", right: "Prawo" };
const HOLD_PL = { strobe: "strobo", fog: "dym", flash: "błysk", blackout: "blackout" };
const HOLD_IDLE = {
  flash: h => `do ${h.max_s} s`,
  strobe: () => "trzymaj, ile chcesz",
  fog: h => `do ${h.max_s} s`,
  blackout: () => "trzymaj, ile chcesz, ma pierwszeństwo przed wszystkim",
};

let info = null, rig = null, scene = null, st = null, status = null, last = null;
let simulated = null, stillShown = "", online = true, loginNeeded = false;

const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const clock = (s, tenths) => {
  if (!(s >= 0)) return "–:–";
  if (tenths) s = Math.round(s * 10) / 10;                    // 59.96 is 1:00.0, not 0:60.0
  const m = Math.floor(s / 60), r = s - m * 60;
  return m + ":" + (tenths ? r.toFixed(1).padStart(4, "0") : String(Math.floor(r)).padStart(2, "0"));
};
const bare = name => name.replace(/\.(mp3|wav|aiff?|flac|m4a|mp4|ogg)$/i, "").replace(/\s+-\s+/, " – ");
const barToSec = bar => st.first_beat + (bar - 1) * 240 / st.bpm;
const at0 = bar => fmtShort(Math.max(0, barToSec(bar)));
const sectionAt = bar => st.sections.find(s => bar >= s.start_bar && bar < s.end_bar);
const silenced = lane => lane.mute || (st.lanes.some(l => l.solo) && !lane.solo);
const swatchOf = label => st && Object.values(st.keys).find(k => k.label === label && k.swatch)?.swatch;
const swHtml = c => c ? `<i class="sw">${c.map(x => `<s style="background:${esc(x)}"></s>`).join("")}</i>` : "";

function toast(text) {
  $("toast").textContent = text; $("toast").hidden = !text;
  clearTimeout(toast.t); if (text) toast.t = setTimeout(() => toast(""), 3000);
}
async function post(path, body = {}) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(() => null);
  if (!r) { toast("Brak połączenia z programem."); return {}; }
  const data = await r.json().catch(() => ({}));
  if (r.status === 403) { loginNeeded = true; renderAlert(); }
  return { status: r.status, ...data };
}

// Where the show is now: VirtualDJ's position (or the pretend one for checks without VirtualDJ).
function now() {
  if (simulated) return simulated;
  if (!last) return { bar: 0, t: 0, playing: false };
  return { bar: barOf(last, st), t: last.t, playing: !!last.playing };
}
// A still only for checks without VirtualDJ: on a pause too the stage shows what the lamps get, with the desk on it.
const stillMode = () => !!st && !!simulated;

// ---------------------------------------------------------------- the track's show (from the editor's state)
const loads = newestOnly();
async function loadState() {
  // While Edycja drives the lights, Występ shows Edycja's track (not whatever lies on a VirtualDJ deck).
  const want = simulated?.path || last?.desk?.path, fresh = loads();
  const r = await fetch("/editor/state" + (want ? "?path=" + encodeURIComponent(want) : "")).catch(() => null);
  if (!r) { online = false; return; }
  const data = await r.json().catch(() => ({}));
  if (!fresh()) return;                              // older than what is shown
  st = r.ok ? data : null;
  renderSlow();
}

function modeNow() {
  if (st.lanes.some(l => l.solo)) return null;
  const all = st.lanes.every(l => l.mute), none = st.lanes.every(l => !l.mute);
  if (!st.auto_mute && all) return "auto";
  if (!st.auto_mute && none) return "hybrid";
  if (st.auto_mute && none) return "manual";
  return null;
}

// ---------------------------------------------------------------- stage overlays
function renderStage() {
  const n = now(), here = !!st && n.bar >= 1 && n.bar <= st.bars + 1;
  const name = st ? bare(st.name) : last?.track ? bare(last.track.name) : "Nic nie gra";
  if ($("tname").textContent !== name) $("tname").textContent = name;
  const meta = st ? `${here ? clock(n.t) : "–:–"} z ${at0(st.bars + 1)}${n.playing || simulated ? "" : ", pauza"}` : info.source === "vdj" ? "Zagraj utwór w VirtualDJ" : "Zagraj utwór w Edycji";
  if ($("tmeta").textContent !== meta) $("tmeta").textContent = meta;
  $("nowlbl").hidden = !st && !last?.track;
  const vdj = !online ? "Brak połączenia z programem" : last?.desk ? "Światłami steruje Edycja (podgląd)"
    : last?.silent ? "VirtualDJ zamilkł" : info.source !== "vdj" ? "Bez VirtualDJ" : !st ? "VirtualDJ nic nie gra" : n.playing ? "VirtualDJ gra" : "VirtualDJ: pauza";
  $("vdj").classList.toggle("on", online && !!st && n.playing && !last?.silent);
  $("vdj").classList.toggle("bad", !online || !!last?.silent);
  if ($("vdjtext").textContent !== vdj) $("vdjtext").textContent = vdj;

  const sec = here ? sectionAt(n.bar) : null;
  $("secbox").hidden = !sec;
  if (sec) {
    $("secbox").style.setProperty("--hi", `var(--hi-${sec.kind})`);
    $("secname").textContent = KIND[sec.kind] || sec.kind;
  }
  const showNext = here && n.playing;
  $("next").hidden = !showNext;
  if (showNext) {
    const next = st.sections.find(s => s.start_bar > n.bar);
    const text = next ? `${KIND[next.kind] || next.kind} o ${at0(next.start_bar)}` : `Koniec o ${at0(st.bars + 1)}`;
    if ($("nexttext").textContent !== text) $("nexttext").textContent = text;
  }
  placeMiniHead();
}
// Both decks heard at once: what each plays and how much of its show is on the lamps.
function renderMixing() {
  const m = simulated ? simulated.mixing : last?.mixing, box = $("mixing");
  box.hidden = !m || !!last?.desk;
  if (box.hidden) return;
  const alone = m.decks.find(d => !d.show) && m.decks.find(d => d.show);     // the other one has no show to mix in
  const first = Math.round(m.decks[0].share * 100);                          // the two always add up to 100
  const html = `<small>Udział w miksie</small>` + m.decks.map((d, i) => {
    const pct = alone ? (d.lead ? 100 : 0) : i ? 100 - first : first;
    return `<div class="d${d.lead ? " lead" : ""}" title="${esc(bare(d.name))}"><b class="num">${d.deck}</b><span>${esc(bare(d.name))}</span>`
      + `<em>${d.lead ? "prowadzi" : d.show ? "" : "bez pokazu"}</em><output class="num">${pct}%</output><i style="--w:${pct}%"></i></div>`;
  }).join("") + (m.faders ? "" : "<small>VirtualDJ nie podaje faderów, światła przechodzą same</small>");
  if (box.dataset.html !== html) { box.innerHTML = html; box.dataset.html = html; }
}
// Which real lamps the show reaches; nothing in the simulator. A lost line says what to do.
function renderLines() {
  const rows = simulated ? simulated.lines : online ? last?.lines || [] : [], box = $("lines");
  const html = rows.map(l => l.joining ? `<span class="wait"><i aria-hidden="true"></i>${esc(l.name)}: łączę…</span>` : `<span${l.ok ? "" : ' class="bad"'}><i aria-hidden="true"></i>${l.ok ? esc(l.name) : `<em><b>${esc(l.name)} nie słuchają programu</b>${esc(l.why)}<small>Obraz pokazuje, jak by to wyglądało.</small></em>`}</span>`).join("");
  if (box.dataset.html !== html) { box.innerHTML = html; box.dataset.html = html; box.hidden = !html; }
}
function renderAlert() {
  const note = loginNeeded ? "Ten komputer potrzebuje kodu panelu. Otwórz panel operatora (/panel.html) i wpisz kod." : (last?.note || "");
  $("alert").textContent = note; $("alert").hidden = !note;
}

// ---------------------------------------------------------------- desk: what the show plays by itself
function renderLayers() {
  const box = $("layers");
  if (!st) {
    $("modetext").textContent = "nic nie gra";
    box.innerHTML = ["auto", "heads", "colors", "accents"].map(g => `<div class="ly off" style="--c:var(--${g})"><b>${{ auto: "Automat", heads: "Głowy", colors: "Kolory", accents: "Akcenty" }[g]}</b><span>–</span></div>`).join("");
    return;
  }
  const b = now().bar, at = i => i.start <= b && i.end > b;
  const m = modeNow();
  $("modetext").textContent = m ? MODE_TEXT[m] : "własny układ ścieżek";
  const laneOf = g => st.lanes.find(l => l.group === g);
  const fromLane = g => { const l = laneOf(g); return l && !silenced(l) ? st.items.find(i => i.lane === l.name && at(i) && i.end - i.start >= 0.6) : null; };
  const loop = !st.auto_mute && st.items.find(i => i.layer === "auto" && i.effect === "autoloop" && at(i));
  const heads = status?.heads ? `${TARGET_LABEL[status.heads] || (status.heads === "up" ? "W górę" : status.heads)} (z pulpitu)` : fromLane("heads")?.label || "z automatu";
  const colorItem = fromLane("colors");
  const colors = status?.palette ? `${status.palette} (z pulpitu)` : colorItem?.label || "z automatu";
  const acc = laneOf("accents");
  const nextHit = st.items.filter(i => i.start > b && (i.layer === "auto" ? !st.auto_mute && i.end - i.start < 0.6 : acc && i.lane === acc.name && !silenced(acc)))    // the same accents as in "Co nadchodzi"
    .sort((x, y) => x.start - y.start)[0];
  const cell = (g, title, text, off) => `<div class="ly${off ? " off" : ""}" style="--c:var(--${g})"><b>${title}</b><span title="${esc(text)}">${esc(text)}</span></div>`;
  box.innerHTML = cell("auto", "Automat", st.auto_mute ? "wyciszony" : loop ? loop.label : "–", st.auto_mute)
    + cell("heads", "Głowy", heads) + cell("colors", "Kolory", colors)
    + cell("accents", "Akcenty", nextHit ? `następny o ${at0(nextHit.start)}` : "do końca utworu brak");
}

// ---------------------------------------------------------------- desk: colours
function buildPalettes() {
  const box = $("pal");
  for (const [name, p] of Object.entries(info.palettes)) {
    const b = document.createElement("button");
    b.dataset.palette = name; b.setAttribute("aria-pressed", "false");
    b.innerHTML = `<b>${esc(name)}</b>${swHtml([...new Set(p.par_colors)].slice(0, 3))}`;
    b.title = "Kliknij jeszcze raz, żeby wrócić do kolorów z pokazu";
    b.onclick = () => post("/panel/set", { palette: status && status.palette === name ? null : name });
    box.append(b);
  }
}

// ---------------------------------------------------------------- desk: where the heads point
let roomTargets = {}, beams = null;
function buildRoom() {
  const r = rig.room, W = r.room.width_m * 100, D = r.room.depth_m * 100, zone = r.crowd_zone;
  const svg = $("room");
  svg.setAttribute("viewBox", `-18 -18 ${W + 36} ${D + 36}`);
  const el = (tag, attrs, parent = svg) => {
    const e = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    parent.append(e); return e;
  };
  el("rect", { x: 0, y: 0, width: W, height: D, class: "wall", rx: 8 });
  el("rect", { x: zone.x1 * 100, y: zone.y1 * 100, width: (zone.x2 - zone.x1) * 100, height: (zone.y2 - zone.y1) * 100, class: "crowd", rx: 10 });
  const dj = r.dj_console;
  el("rect", { x: dj.x * 100 - 55, y: dj.y * 100 - 32, width: 110, height: 64, rx: 8, class: "console" });
  beams = el("g", {});
  const cx = (zone.x1 + zone.x2) / 2, cy = (zone.y1 + zone.y2) / 2;
  const points = { console: [dj.x, dj.y], centre: [cx, cy], left: [zone.x1 + (zone.x2 - zone.x1) / 4, cy], right: [zone.x1 + 3 * (zone.x2 - zone.x1) / 4, cy] };
  const reach = Math.min(48, (points.right[0] - points.centre[0]) * 50);      // half of what one spot takes: the three in a row never overlap
  for (const [key, [x, y]] of Object.entries(points)) {
    const g = el("g", { class: "target", tabindex: 0, role: "button", "aria-pressed": "false", "aria-label": `Głowy na: ${TARGET_LABEL[key]}` });
    el("circle", { cx: x * 100, cy: y * 100, r: 28 }, g);
    el("rect", { x: x * 100 - reach, y: y * 100 - 48, width: reach * 2, height: 112, class: "hit" }, g);   // at least 40 px to click at 1920×1080
    const lab = { console: [0, 62, "middle"], centre: [0, -44, "middle"], left: [0, 60, "middle"], right: [0, 60, "middle"] }[key];   // clear of each other in a long, narrow room
    el("text", { x: x * 100 + lab[0], y: y * 100 + lab[1], "text-anchor": lab[2] }, g).textContent = TARGET_LABEL[key];
    const pick = () => post("/panel/set", { heads: status && status.heads === key ? null : key });
    g.addEventListener("click", pick);
    g.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
    roomTargets[key] = { g, x: x * 100, y: y * 100 };
  }
  for (const f of rig.fixtures.filter(f => f.kind === "head")) el("circle", { cx: f.pos[0] * 100, cy: f.pos[1] * 100, r: 14, class: "head" });
  for (const [key, label] of [[null, "Głowy z pokazu"], ["up", "W górę"]]) {
    const b = document.createElement("button");
    b.dataset.heads = key ?? ""; b.textContent = label; b.setAttribute("aria-pressed", "false");
    b.onclick = () => post("/panel/set", { heads: key });
    $("headchips").append(b);
  }
}
function drawBeams(target) {
  beams.innerHTML = "";
  const t = roomTargets[target]; if (!t) return;
  for (const f of rig.fixtures.filter(f => f.kind === "head")) {
    const l = document.createElementNS(SVG, "line");
    l.setAttribute("x1", f.pos[0] * 100); l.setAttribute("y1", f.pos[1] * 100); l.setAttribute("x2", t.x); l.setAttribute("y2", t.y); l.setAttribute("class", "beam");
    beams.append(l);
  }
}

// ---------------------------------------------------------------- desk: live effects (hold to keep)
for (const button of document.querySelectorAll(".hold[data-name]")) {
  const name = button.dataset.name;
  const hold = holding(what => post(`/panel/${what}`, { name }), {
    refused: r => { if (r.status) toast(`${button.querySelector("b").textContent}: ${r.reason || r.error || "nie teraz"}`); } });     // no status: "no connection" is said already
  const stop = hold.stop;
  const start = () => {
    // Not available now (smoke pause, fog locked): say why and light nothing. The server would refuse anyway.
    if (button.classList.contains("wait") || button.classList.contains("locked")) {
      toast(`${button.querySelector("b").textContent}: ${button.querySelector("span:not(.meter)").textContent}`); return;
    }
    hold.start();
  };
  button.addEventListener("pointerdown", e => { e.preventDefault(); button.setPointerCapture(e.pointerId); start(); });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) button.addEventListener(ev, stop);
  button.addEventListener("keydown", e => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); start(); } });
  button.addEventListener("keyup", e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); stop(); } });
  button.addEventListener("blur", stop);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState !== "visible") stop(); });
  button.addEventListener("contextmenu", e => e.preventDefault());
}
addEventListener("blur", () => document.querySelectorAll(".hold[data-name]").forEach(b => b.dispatchEvent(new Event("lostpointercapture"))));
$("uv").onclick = () => post("/panel/set", { uv: !(status && status.uv) });
// The head preview from pozycje.html outranks the show; say so while it is on. Turning it off is the same request
// pozycje.html sends ("Pokaz (bez podglądu)"); only on a click, never by itself.
$("pwoff").onclick = async () => {
  const r = await fetch("/bank/preview", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ off: true }) }).catch(() => null);
  if (!r) return toast("Brak połączenia z programem.");
  if (r.status === 403) { loginNeeded = true; renderAlert(); return; }
  toast(r.ok ? "Podgląd głów wyłączony, gra pokaz." : "Nie udało się wyłączyć podglądu.");
};
const previewOn = () => !!(simulated ? simulated.preview : last?.preview);
function renderPreviewWarn() { $("pwarn").hidden = !previewOn(); $("planhint").textContent = previewOn() ? "teraz działa podgląd głów" : "kliknij w planie"; }
$("program").onclick = async () => { const r = await post("/panel/reset"); if (r.ok) toast(backToShow(stillLit(last?.status, last?.looks, HOLD_PL))); else if (r.status) toast(r.error || "Nie udało się wrócić do pokazu."); };

const pauseStart = {};
function renderDesk() {
  if (!status) return;
  for (const [name, h] of Object.entries(status.holds)) {
    const b = $(`h-${name}`); if (!b) continue;
    const meter = b.querySelector(".meter"), note = b.querySelector("span:not(.meter)");
    const locked = name in info.allow && !info.allow[name];
    b.classList.toggle("on", h.on);
    b.classList.toggle("wait", !h.on && h.pause_s > 0);
    b.classList.toggle("locked", locked && !h.on && !(h.pause_s > 0));
    let text, fill = 0;
    if (h.on && h.left_s == null) { text = "gra"; fill = 1; }
    else if (h.on) { text = `jeszcze ${Math.max(0, h.left_s).toFixed(0)} s`; fill = Math.max(0, h.left_s) / h.max_s; delete pauseStart[name]; }
    else if (h.pause_s > 0) {
      pauseStart[name] = Math.max(pauseStart[name] || 0, h.pause_s);
      text = `przerwa jeszcze ${Math.ceil(h.pause_s)} s`; fill = h.pause_s / pauseStart[name];   // shrinks to the end of the pause
    } else {
      delete pauseStart[name];
      text = locked ? "wyłączone w ustawieniach" : HOLD_IDLE[name](h);
    }
    meter.style.width = `${(fill * 100).toFixed(1)}%`;
    b.setAttribute("aria-disabled", String(b.classList.contains("wait") || b.classList.contains("locked")));
    if (note.textContent !== text) note.textContent = text;
  }
  $("uv").setAttribute("aria-pressed", String(!!status.uv));
  $("uv").querySelector("span").textContent = status.uv ? "świeci, kliknij: zgaś" : "kliknij, żeby zapalić";
  for (const b of $("pal").children) b.setAttribute("aria-pressed", String(b.dataset.palette === status.palette));
  for (const [key, t] of Object.entries(roomTargets)) { const sel = !previewOn() && status.heads === key; t.g.classList.toggle("sel", sel); t.g.setAttribute("aria-pressed", String(sel)); }
  for (const b of $("headchips").children) b.setAttribute("aria-pressed", String(!previewOn() && (b.dataset.heads || null) === (status.heads ?? null)));
  drawBeams(previewOn() ? null : status.heads);
}

// ---------------------------------------------------------------- desk: what's coming (next 32 bars)
let miniSpan = null;
function renderMini() {
  const box = $("mini");
  if (!st) { miniSpan = null; box.innerHTML = `<div class="empty">Gdy ${info.source === "vdj" ? "VirtualDJ" : "Edycja"} zagra utwór, tutaj pokaże się najbliższa minuta jego pokazu.</div>`; return; }
  const b = Math.max(1, now().bar || 1);
  let from = Math.max(1, Math.floor(b) - 3), to = from + 32;
  if (to > st.bars + 1) { to = st.bars + 1; from = Math.max(1, to - 32); }
  miniSpan = [from, to];
  const span = to - from, pct = x => `${((Math.max(from, x) - from) / span) * 100}%`, wid = (x, y) => `${((Math.min(to, y) - Math.max(from, x)) / span) * 100}%`;
  const vis = (x, y) => y > from && x < to;
  const rows = [];
  let ticks = "";
  const wide = (box.clientWidth || 900) * 0.87;
  for (const k of timeTicks({ from, to }, st, wide)) if ((k.bar - from) / span * wide < wide - 40) ticks += `<div class="tick" style="left:${pct(k.bar)}"><b>${k.label}</b></div>`;
  rows.push(`<div class="row ruler"><div class="hd" id="mininow"></div><div class="bd">${ticks}</div></div>`);
  rows.push(`<div class="row sections"><div class="hd"></div><div class="bd">${st.sections.filter(s => vis(s.start_bar, s.end_bar)).map(s =>
    `<div class="sec" style="--c:var(--sec-${s.kind});left:${pct(s.start_bar)};width:${wid(s.start_bar, s.end_bar)}">${KIND[s.kind] || esc(s.kind)}</div>`).join("")}</div></div>`);
  const homeAuto = g => g === "home" && st.home_own && !st.auto_mute ? st.home_auto || [] : [];     // what the automation gives the home lamps
  const itemHtml = (i, lc, more = "") => {
    const short = i.end - i.start < 0.6;
    return `<div class="it${short ? " mark" : ""}${more}" style="--lc:var(--${lc});left:${pct(i.start)};${short ? "" : `width:${wid(i.start, i.end)}`}" title="${esc(i.label)}">${short ? "" : swHtml(i.effect === "palette" && swatchOf(i.label)) + `<em>${esc(i.label)}</em>`}</div>`;
  };
  rows.push(`<div class="row" style="--lc:var(--auto)"><div class="hd">Automat</div><div class="bd">${st.auto_mute ? "" : st.items.filter(i => i.layer === "auto" && i.effect !== "laser" && i.effect !== "uv" && vis(i.start, i.end)).map(i => itemHtml(i, "auto")).join("")}</div></div>`);
  for (const [g, title] of [["heads", "Głowy"], ["colors", "Kolory"], ["accents", "Akcenty"], ["lasers", "Laser"], ["fx", "UV i dym"], ["home", "Dom"], ["fade", "Jasność"]]) {
    const lane = st.lanes.find(l => l.group === g);
    if (g === "fade" && !st.items.some(i => i.effect === g)) continue;
    if (g === "fx" && !st.items.some(i => i.effect === "uv" || i.effect === "fog")) continue;
    if (g === "lasers" && !st.items.some(i => i.effect === "laser")) continue;
    if (!lane || !homeAuto(g).length && !st.items.some(i => i.lane === lane.name || i.effect === "laser" && g === "lasers" || i.effect === "uv" && g === "fx")) continue;   // a lane empty in the whole track says nothing
    const items = !silenced(lane) ? st.items.filter(i => i.lane === lane.name && vis(i.start, i.end)) : [];
    if (!st.auto_mute) items.push(...st.items.filter(i => i.layer === "auto" && (g === "lasers" && i.effect === "laser" || g === "fx" && i.effect === "uv") && vis(i.start, i.end)));
    rows.push(`<div class="row" style="--lc:var(--${g})"><div class="hd">${title}</div><div class="bd">${homeAuto(g).filter(i => vis(i.start, i.end)).map(i => itemHtml(i, g, " auto")).join("")}${items.map(i => itemHtml(i, g)).join("")}</div></div>`);
  }
  rows.push(`<div class="over"><div class="play" id="miniplay"></div></div>`);
  box.classList.toggle("tight", rows.length > 8);     // ruler, parts, 6 lanes, playhead
  box.innerHTML = rows.join("");
  placeMiniHead();
}
function placeMiniHead() {
  const ph = $("miniplay"); if (!ph || !miniSpan) return;
  const n = now(), [from, to] = miniSpan;
  const on = n.bar >= from && n.bar <= to;
  ph.hidden = !on; if (!on) return;
  ph.style.left = `${((n.bar - from) / (to - from)) * 100}%`;
  const text = clock(n.t, true), box = $("mininow");
  if (box.textContent !== text) box.textContent = text;
  // keep the window moving with the music
  if (n.bar > from + 8 && to < st.bars + 1) renderMini();
}

// ---------------------------------------------------------------- stage: frames or a still of the show
async function showStill() {
  if (!scene || !stillMode()) return;
  const n = now();
  let bar = n.bar >= 1 ? n.bar : 0;
  if (!bar) { const d = st.sections.find(s => s.kind === "drop") || st.sections[0]; bar = d ? Math.min(d.start_bar + 1.5, d.end_bar - 0.25) : 1; }
  bar = Math.min(st.bars + 0.99, Math.max(1, bar));
  if (simulated?.dark) { stillShown = "dark"; scene.apply(new Uint8Array(512)); return; }
  const key = `${st.path}|${bar.toFixed(2)}|${st.items.length}|${st.style}|${JSON.stringify(st.style_blocks)}`;
  if (key === stillShown) return;
  stillShown = key;
  const r = await fetch(`/editor/frame?path=${encodeURIComponent(st.path)}&bar=${bar}`).then(x => x.ok ? x.json() : null).catch(() => null);
  if (key !== stillShown) return;                    // another place was asked for meanwhile
  if (!r) { stillShown = ""; return; }
  if (!stillMode()) return;
  const bin = atob(r.dmx), dmx = new Uint8Array(512); for (let i = 0; i < 512; i++) dmx[i] = bin.charCodeAt(i);
  scene.apply(dmx, true); scene.home(r.home);
}
function renderSlow() { renderLayers(); renderMini(); renderStage(); renderDesk(); showStill(); }

// ---------------------------------------------------------------- start
const get = async p => { const r = await fetch(p); if (!r.ok) throw new Error(`${p}: ${r.status}`); return r.json(); };
try { [info, rig] = await Promise.all([get("/live/info"), get("/live/rig.json")]); }
catch (e) { $("alert").textContent = `Brak połączenia z programem: ${e.message}`; $("alert").hidden = false; throw e; }
$("code").textContent = info.code || "····";
$("codebox").hidden = !(info.lan && info.panel_urls.length);          // no code to type in when no phone can connect
$("urls").textContent = info.lan && info.panel_urls.length ? info.panel_urls[info.panel_urls.length - 1].replace(/^http:\/\//, "") : "Panel na telefonie jest wyłączony";
buildPalettes(); buildRoom();
if (typeof THREE !== "undefined") {
  scene = createScene(rig, $("view"));
  new ResizeObserver(() => scene.resize()).observe($("view"));
  scene.resize();
} else { $("alert").textContent = "Nie wczytała się scena 3D (brak internetu). Przyciski działają."; $("alert").hidden = false; }

// On the DJ computer the panel needs no code; an empty change is a harmless check (the server says 403 otherwise).
post("/panel/set", {});

const stream = new EventSource("/live/stream");
let heard = 0;                          // when the program last spoke: an open line that went quiet is no connection either
const lost = () => { online = false; renderStage(); renderLines(); };
setInterval(() => { if (heard && !simulated && online && performance.now() - heard > 2500) lost(); }, 1000);
stream.onmessage = e => {
  if (simulated) return;
  heard = performance.now();
  const before = last?.desk?.path, track = last?.track?.name;
  last = JSON.parse(e.data);
  if ((last.desk?.path || null) !== (before || null) || track !== last.track?.name) loadState();   // Edycja took or gave back the lights, or another track leads
};
stream.onerror = lost;
let shown = null, slowAt = 0;
requestAnimationFrame(function loop(ts) {
  if (last && last !== shown && !simulated) {
    shown = last; online = true; status = last.status;
    if (scene && last.dmx && !stillMode()) { stillShown = ""; const bin = atob(last.dmx), dmx = new Uint8Array(512); for (let i = 0; i < 512; i++) dmx[i] = bin.charCodeAt(i); scene.apply(dmx); scene.home(last.home); }
    scene?.setHaze(last.haze ?? null);
    renderStage(); renderMixing(); renderLines(); renderAlert(); renderPreviewWarn();
    if (ts - slowAt > 120) { slowAt = ts; renderDesk(); renderLayers(); if (stillMode()) showStill(); }
  }
  scene?.render();
  requestAnimationFrame(loop);
});
setInterval(() => { if (document.visibilityState === "visible") loadState(); }, 3000);
await loadState();

// ---------------------------------------------------------------- the live mixer (Występ only, never in a show)
const MIX = [
  ["auto", "Automat", "Jasność tego, co świeci automat", 0, 100, "--auto"],
  ["manual", "Moje klocki", "Jasność twoich akcentów i klocków solo", 0, 100, "--play"],
  ["heads", "Głowy", "Jasność głów", 0, 100, "--heads"],
  ["pars", "PAR-y", "Jasność PAR-ów", 0, 100, "--colors"],
  ["cob", "COB", "Jasność COB", 0, 100, "--accents"],
];
const KNOBS = [
  ["move_rate", "Tempo ruchu", "Jak szybko ruszają się głowy (100% = jak w pokazie)", 25, 200],
  ["move_size", "Wielkość", "Jak szeroko ruszają się głowy (0% = stoją)", 0, 150],
  ["strobe_rate", "Strobo", "Szybkość strobo, najwyżej 12 błysków na sekundę", 25, 200],
];
let mix = null, mixHeld = false;
function fader([name, label, title, min, max, c]) {
  const v = Math.round((mix?.[name] ?? 1) * 100);
  return `<div class="fader${v !== 100 ? " moved" : ""}" title="${title}"${c ? ` style="--c:var(${c})"` : ""}>
    <output id="mo-${name}" class="${v === 0 ? "off" : ""}">${v}%</output>
    <span class="trk" style="--at:${((100 - min) / (max - min)).toFixed(3)}"><input type="range" id="m-${name}" min="${min}" max="${max}" step="5" value="${v}" aria-label="${label}"></span>
    <label for="m-${name}">${label}</label></div>`;
}
function showFader(name, value) {                         // one fader as `value` (0..1), without rebuilding it
  const el = $("m-" + name), out = $("mo-" + name), v = Math.round(value * 100);
  el.value = v; out.textContent = `${v}%`; out.classList.toggle("off", v === 0);
  el.closest(".fader").classList.toggle("moved", v !== 100);
}
function renderMix() {
  if (!mix) return;
  $("mixfaders").innerHTML = MIX.map(fader).join("");
  $("mixknobs").innerHTML = KNOBS.map(fader).join("");
  for (const [name, label] of [...MIX, ...KNOBS]) {
    const el = $("m-" + name);
    let busy = false, again = false;
    const send = async () => {                         // at most one request in flight; the last value always goes
      if (busy) { again = true; return; }
      busy = true;
      const r = await post("/live/mix", { [name]: +el.value / 100 });
      busy = false;
      if (r.mix) mix = r.mix;
      else { toast(r.error || "Mikser nie przyjął zmiany."); if (!mixHeld) showFader(name, mix[name]); return; }
      if (again) { again = false; send(); }
    };
    el.oninput = () => { showFader(name, +el.value / 100); send(); };
    el.onpointerdown = () => { mixHeld = true; };
    el.onpointerup = el.onblur = () => { mixHeld = false; };
    const tag = el.closest(".fader").querySelector("label");
    tag.title = `Klik: ${label} na 100%`;
    tag.onclick = e => { e.preventDefault(); if (+el.value !== 100) { showFader(name, 1); send(); } };
  }
}
async function loadMix() {
  if (mixHeld || simulated) return;
  const r = await fetch("/live/mix").then(x => x.ok ? x.json() : null).catch(() => null);
  if (!r?.mix) return;
  mix = r.mix;
  showLasers();
  if (mixHeld) return;
  for (const [name] of [...MIX, ...KNOBS]) showFader(name, mix[name]);   // in place: the focus stays where it was
}
$("mixreset").onclick = async () => { const r = await post("/live/mix", { reset: true }); if (r.mix) { mix = r.mix; renderMix(); toast("Mikser na 100%."); } };
mix = { auto: 1, manual: 1, heads: 1, pars: 1, cob: 1, move_rate: 1, move_size: 1, strobe_rate: 1, fog: 1, lasers: 1 };
renderMix();
loadMix();
setInterval(() => { if (document.visibilityState === "visible") loadMix(); }, 3000);

// ---------------------------------------------------------------- the light against the music, and the lasers' switch
const leadText = v => v === 0 ? "równo z muzyką" : `${Math.abs(v)} ms ${v > 0 ? "wcześniej" : "później"}`;
for (const name of ["stage", "home"]) {
  const el = $("lead-" + name), show = () => { $("leadv-" + name).textContent = leadText(+el.value); };
  let busy = false, again = false;
  const send = async () => {
    if (busy) { again = true; return; }
    busy = true;
    const r = await post("/live/lead", { [name]: +el.value });
    busy = false;
    if (!r.lead) toast(r.error || "Nie udało się przestawić czasu świateł.");
    if (again) { again = false; send(); }
  };
  el.oninput = () => { show(); send(); };
  el.ondblclick = () => { el.value = 0; show(); send(); };
  show();
}
fetch("/live/lead").then(r => r.ok ? r.json() : null).then(r => { if (r) for (const [k, v] of Object.entries(r.lead)) { $("lead-" + k).value = v; $("leadv-" + k).textContent = leadText(v); } }).catch(() => null);
const showLasers = () => { if (!info.allow.lasers) { $("lasers").disabled = true; $("lasers").textContent = "Lasery wyłączone w ustawieniach"; return; }
  const on = (mix?.lasers ?? 1) > 0; $("lasers").setAttribute("aria-pressed", String(on)); $("lasers").textContent = on ? "Lasery włączone" : "Lasery wyłączone"; };
$("lasers").onclick = async () => { const r = await post("/live/mix", { lasers: (mix?.lasers ?? 1) > 0 ? 0 : 1 }); if (r.mix) { mix = r.mix; showLasers(); toast(mix.lasers ? "Lasery znów grają w pokazach." : "Lasery wyłączone, dopóki ich nie włączysz."); } };
showLasers();

window.__wystep = {
  state: () => st, status: () => status, now,
  // Checks and screenshots without VirtualDJ: pretend this track plays at `bar`, with an optional operator status.
  // Nothing is sent to the server; reload the page to undo.
  simulate: async ({ path, bar, playing = true, holds = {}, palette = null, heads = null, uv = false, dark = false, preview = false, mixing = null, lines = [] }) => {
    for (let i = 0; i < 30 && !status; i++) await new Promise(r => setTimeout(r, 100));   // the server's real limits
    stream.close();
    simulated = { path, bar, t: 0, playing, dark, preview, mixing, lines };
    await loadState();
    if (st) simulated.t = barToSec(bar);
    const base = status?.holds || Object.fromEntries(["strobe", "fog", "flash", "blackout"].map(n => [n, { on: false, max_s: 2, left_s: null, pause_s: 0 }]));
    status = { holds: Object.fromEntries(Object.entries(base).map(([n, h]) => [n, { ...h, on: false, pause_s: 0, ...(holds[n] || {}) }])), palette, heads, uv, master: 1 };
    stillShown = ""; renderSlow(); renderPreviewWarn(); renderMixing(); renderLines();
  },
};
