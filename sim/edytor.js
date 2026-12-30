// Lighting Director, Edycja ("Montażownia"): the track's show on a timeline (sections, sound, AUTO, your recorded
// lanes), the live 3D stage, and a context panel that follows what you do: recording, a selected block, or sections.
// The keyboard and on-screen pads record while the track plays (the server quantises, punches and caps holds).
import { createScene } from "./scene.js";
import { filterTracks, sortTracks, together, bestFirst, fmtDate, fmtEdited, fmtLen, norm } from "./library.js";
import { fullView, barToFrac, fracToBar, zoomAt, pan, snap, timeTicks, moveBoundary, splitAt, mergeNext, setKind, toPost,
         dragItem, edgeAt, coveredParts, stackOrder, levelAt, drawnSpan, fmtTime, parseTime, nudge, groupShift, snapDelta, faderParts, faderAt,
         barNear, fmtShort, secToBar as gridSecToBar, dragStyleBlock, styleGaps, centred, barThumb, thumbPan, fineGrid, spare, cutBar, sideBySide,
         removeAt, startAt, curveAt, curveMove, curveAdd, curveDrop } from "./timeline.js";
import { prepare, columns, paint, WAVE } from "./waveform.js";
import { inTurn, newestOnly, holding, outbox, barOf } from "./commands.js";
import { playlistReview } from "./playlist-review.js";
import { localPreview } from "./local-preview.js";

const $ = id => document.getElementById(id);
const KIND = { intro: "Intro", groove: "Groove", break: "Przerwa", build: "Build", drop: "Drop", outro: "Outro" };
const GROUP_PL = { heads: "głowy", colors: "kolory głów", par_colors: "kolory PAR", accents: "akcenty", lasers: "laser", fx: "UV i dym", home: "dom", fade: "jasność" };
const GROUP_TITLE = { heads: "Głowy", colors: "Kolory głów", par_colors: "Kolory PAR", accents: "Akcenty", lasers: "Laser", fx: "UV i dym", home: "Dom", fade: "Jasność" };
const HOME_PL = { spots: "Spoty Hue", hexa: "Hexa", glide: "Glide", strips: "Listwy", back: "Za monitorem" };
const noKeys = group => group === "fade" || group === "home";      // lanes drawn with the mouse, not recorded
const LAMPS_PL = { heads: "Głowy", pars: "PAR-y", cob: "COB" };
const FADE_PL = { ...LAMPS_PL, home: "Dom" };                      // what a "Jasność" block dims
const BARS_PL = { 8: "8", 4: "4", 2: "2", 1: "1", 0.5: "1/2", 0.25: "1/4", 0.125: "1/8", 0.0625: "1/16" };
// Rows as on the keyboard: digits for the pars' colours, then heads, the heads' colours, and one row of what you hold:
// accents, lasers, UV and smoke. Four rows, so that all the keys are seen without scrolling.
const KB_ROWS = [{ group: "par_colors", keys: "12345678", offset: 0, beside: [{ group: "accents", keys: "09" }] },
                 { group: "heads", keys: "qwertyui", offset: 0.3, beside: [{ group: "accents", keys: "op" }] },
                 { group: "colors", keys: "asdfghjk", offset: 0.5 }, { group: "accents", keys: "zxcv", offset: 0.5, beside: [{ group: "lasers", keys: "bn" }, { group: "fx", keys: "lm" }] }];
const QUANT = [[0, "Dokładnie"], [1, "1/4"], [0.5, "1/8"], [0.25, "1/16"], [0.125, "1/32"]];
// What blocks land on when you drag, draw or cut them (parts of a bar), and the lengths one click gives a block.
const GRIDS = [[1, "takt"], [0.25, "1/4 (bit)"], [1 / 8, "1/8"], [1 / 16, "1/16"], [1 / 32, "1/32"], [1 / 64, "1/64"], [0, "bez siatki"]];
const LENGTHS = [[1 / 64, "1/64"], [1 / 32, "1/32"], [1 / 16, "1/16"], [1 / 8, "1/8"], [1 / 4, "1/4"], [1 / 2, "1/2"], [1, "1"]];
const OFF = { strobe: "strobe", laser: "lasers", fog: "fog" };          // effect -> its switch in the settings file
const HOLD_NAMES = { strobe: "strobo", fog: "dym", flash: "błysk", blackout: "blackout", uv: "UV" };

let nudging = null, nudgeSaving = null;           // a block moved with the arrows, not saved yet (see flushNudge)
let st = null, path = null, selected = null, armed = new Set(), held = new Set();
// Several blocks at once: `picked` holds them all (`selected` is one of them); one block alone: `picked` is empty.
let picked = new Set();
const chosen = () => selected === null ? [] : picked.size > 1 && picked.has(selected) ? [...picked] : [selected];
const mineOnly = ids => ids.filter(id => st.items.some(i => i.id === id && i.layer !== "auto"));
let stylePick = null;                             // the style block picked on the timeline, by the bar it starts at
function pick(ids) { stylePick = null; if (ids.length) dropPreview(); selected = ids.length ? ids[0] : null; picked = new Set(ids.length > 1 ? ids : []); }
function markPicked() {
  const on = new Set(chosen());
  for (const el of document.querySelectorAll(".tl-item[data-id]")) el.classList.toggle("sel", on.has(+el.dataset.id));
}
let dragging = false;  // a drag on the timeline is under way: nothing re-renders it meanwhile (it would pull the rows away)
let view = null;      // the part of the track the timeline shows, in bars ({from, to}); the whole track until you zoom
let source = "vdj";   // who drives the lights while you edit: "desk" = Edycja plays the track itself, "vdj" = VirtualDJ
let simulated = false, stillAt = null, stillShown = "";   // set only by window.__edytor.simulate (screenshots and checks without VirtualDJ)
let playlistPreview = false, demo = null, editorBoot = true;
let secPick = null, panelKind = "", savedAt = 0;
let live = { bar: 0, t: 0, playing: false, status: null, online: true, desk: null, onAir: false };
const rec = { mode: "overdub", quant: 0, punch: false, from: 1, to: 9, latency: 0 };

const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const takty = n => n === 1 ? "takt" : (n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14)) ? "takty" : "taktów";
const klocki = n => `${n} ${n === 1 ? "klocek" : takty(n) === "takty" ? "klocki" : "klocków"}`;
const clock = (s, tenths) => {
  if (!(s >= 0)) return "–:–";
  if (tenths) s = Math.round(s * 10) / 10;                    // 59.96 is 1:00.0, not 0:60.0
  const m = Math.floor(s / 60), r = s - m * 60;
  return m + ":" + (tenths ? r.toFixed(1).padStart(4, "0") : String(Math.floor(r)).padStart(2, "0"));
};
const bare = name => name.replace(/\.(mp3|wav|aiff?|flac|m4a|mp4|ogg)$/i, "").replace(/\s+-\s+/, " – ");
const barToSec = bar => st.first_beat + (bar - 1) * 240 / st.bpm;
// Minutes everywhere you read: whole seconds for the parts of the track, tenths for blocks.
const at0 = bar => fmtShort(Math.max(0, barToSec(bar))), at1 = bar => clock(Math.max(0, barToSec(bar)), true);
const clockLen = bars => { const s = bars * 240 / st.bpm; return s < 60 ? secs(bars) : `${fmtShort(s)} min`; };
const secs = bars => { const s = Math.abs(bars) * 240 / st.bpm; return `${s < 1 ? s.toFixed(2) : +s.toFixed(1)} s`.replace(".", ","); };
const sectionAt = bar => st.sections.find(s => bar >= s.start_bar && bar < s.end_bar);
const laneOf = name => st.lanes.find(l => l.name === name);
const soloOn = () => st.lanes.some(l => l.solo);
const silenced = lane => lane.mute || (soloOn() && !lane.solo);
const swatchOf = label => Object.values(st.keys).find(k => k.label === label && k.swatch)?.swatch;
const keyOf = (label, group) => Object.entries(st.keys).find(([, k]) => k.label === label && (!group || k.group === group))?.[0];
// Edycja plays the track itself (source "desk") and the server took it (the stream says so): the stage shows the
// live frames for where the player stands, paused too, with the keys you try.
const deskOn = () => !!st && source === "desk" && !simulated;
const deskHere = () => deskOn() && !!live.desk;
// Edycja's own player is "here" before bar 1 too (the intro before the beat grid starts, up to 0:00).
const hereNow = () => st && (deskHere() ? live.bar <= st.bars + 1 : st.playing_here && live.bar >= 1 && live.bar <= st.bars + 1);
// Otherwise, while VirtualDJ doesn't play this track, the stage shows a still of the show at a chosen bar.
const stillMode = () => !!st && !deskHere() && (!st.playing_here || simulated);
function stillBar() {
  if (simulated) return live.bar;
  if (stillAt) return stillAt;
  const it = selected !== null && st.items.find(i => i.id === selected);
  if (it) return it.start;
  // A bit into the section: its first beat is often a one-off hit (a white flash) that hides the look.
  const into = sec => sec ? Math.min(sec.start_bar + 1.5, sec.end_bar - 0.25) : 1;
  const sb = styleBlock();
  if (sb) return into(sb);
  if (secPick) return into(st.sections.find(s => s.start_bar === secPick));
  if (rec.punch) return Math.min(rec.from + 1.5, Math.max(rec.from, rec.to - 0.25));
  return into(st.sections.find(s => s.kind === "drop") || st.sections[0]);
}
const visibleBar = () => hereNow() ? live.bar : stillBar();
window.LDInspectorContext = () => ({
  path: st?.path, bar: st ? visibleBar() : null, time: at1, fixtureAt: (x, y) => scene?.fixtureAt(x, y)
});
async function showStill() {
  if (!scene || !stillMode() || director?.comparison || playlistPreview || demo) return;
  const bar = Math.min(st.bars + 0.99, Math.max(1, stillBar()));
  const mine = st.items.filter(i => i.layer !== "auto").map(i => [i.start, i.end, i.label, i.solo, i.gain, i.from, i.to, i.groups, i.look, i.colors, i.level, i.tempo, i.curve, i.blink, i.laser, i.on, i.color, i.move, i.swatch]);
  const key = `${st.path}|${bar}|${st.items.length}|${JSON.stringify(mine)}|${st.style}|${JSON.stringify(st.style_blocks)}|${st.auto_mute}|${st.home_own}|${st.sense}|${st.contrast}|${st.lanes.map(l => +!!l.mute + "" + +!!l.solo).join("")}`;
  if (key === stillShown) return;
  stillShown = key;
  const r = await fetch(`/editor/frame?path=${encodeURIComponent(st.path)}&bar=${bar}`).then(x => x.ok ? x.json() : null).catch(() => null);
  if (key !== stillShown) return;                  // another place was asked for meanwhile: this picture is late
  if (!r) { stillShown = ""; return; }             // no picture: asked again the next time
  if (!stillMode() || director?.comparison || playlistPreview || demo) return;
  const bin = atob(r.dmx), dmx = new Uint8Array(512); for (let i = 0; i < 512; i++) dmx[i] = bin.charCodeAt(i);
  scene.apply(dmx, true); scene.home(r.home); scene.setLaserDark?.(r.laser_only === true);
}

// "Czułość": how much the automation plays the hits it hears. The lights follow while you drag; it is saved (one step
// for Cofnij) when you let go.
let contrastHeld = false;
const contrastShow = v => { $("contrast").value = v; $("contrastv").textContent = `${v}%`; };
$("contrast").oninput = async e => {
  const v = +e.target.value; contrastHeld = true; contrastShow(v);
  clearTimeout(contrastShow.h); contrastShow.h = setTimeout(async () => { if (contrastHeld && await post("/editor/contrast", { value: v / 100, hold: true })) { stillShown = ""; showStill(); } }, 80);
};
$("contrast").onchange = async e => {
  const v = +e.target.value; contrastHeld = false; clearTimeout(contrastShow.h);
  await post("/editor/contrast", { value: v / 100 }); stillShown = ""; e.target.blur(); load();
};
let senseHeld = false;
function senseShow(v) {
  $("sense").value = v;
  $("sensew").textContent = !st?.heard ? (st?.heard_pending ? "słucham…" : "brak dźwięku") : v === 0 ? "wyłączona" : v <= 30 ? "delikatnie" : v <= 60 ? "w rytm" : v <= 85 ? "mocno" : "ostry meksyk";
  $("sensev").textContent = st?.heard ? `${v}%` : "";
}
$("sense").oninput = async e => {
  const v = +e.target.value; senseHeld = true; senseShow(v);
  clearTimeout(senseShow.h); senseShow.h = setTimeout(async () => { if (senseHeld && await post("/editor/sense", { value: v / 100, hold: true })) { stillShown = ""; showStill(); } }, 60);
};
$("sense").onchange = async e => {
  const v = +e.target.value; senseHeld = false; clearTimeout(senseShow.h);
  await post("/editor/sense", { value: v / 100 }); stillShown = ""; load();
};

function flash(text, bad = true) {
  $("msg").textContent = text; $("msg").hidden = !text; $("msg").classList.toggle("bad", bad);
  clearTimeout(flash.t); if (text) flash.t = setTimeout(() => flash(""), 4500);
}
function markSaved() {
  savedAt = Date.now();
  lib.at = 0;
  $("saved").textContent = tapes.size() ? "Niezapisane" : "Zapisano";
}
// One command to the program: {data} when it is done, {error} when it is not (refused: it said no, so asking again
// changes nothing). It is for the track on the screen at this moment, whatever opens before it is sent.
async function ask(url, body = {}, own = false) {
  const at = st?.path ?? path, sent = JSON.stringify(at ? { path: at, ...body } : body);
  if (!own) { await flushNudge(); await changes.idle(); }    // what you moved or set before goes first
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: sent, signal: AbortSignal.timeout(15000) }).catch(() => null);    // one without an answer never holds up the ones after it
  if (!r) return { error: "Program nie odpowiada. Sprawdź, czy działa, i spróbuj jeszcze raz." };
  if (r.status === 403) return { error: "Najpierw zaloguj się kodem w panelu operatora." };
  const data = await r.json().catch(() => ({}));
  if (!r.ok || data.ok === false) return { error: data.error || "Nie przyjęto.", refused: r.status < 500 };
  return { data };
}
const flying = new Set();                         // commands without an answer yet (see settle)
async function post(url, body = {}, own = false) {
  const asked = ask(url, body, own);
  flying.add(asked);
  const { data, error } = await asked;
  flying.delete(asked);
  if (error) { $("saved").textContent = ""; flash(error); return null; }
  markSaved();
  return data;
}
// Settings of one block (its brightness, its lamps): two quick clicks arrive in order, both for this block of this track.
const changes = inTurn();
$("staged-dynamics").onchange = async e => {
  if (!st) return;
  await endRecording();
  await change("/editor/dynamics", { on: e.target.checked });
};
let changesWaiting = 0;
async function change(url, body) {
  const at = st.path, first = flushNudge();
  changesWaiting++;
  await changes(async () => { await first; return post(url, { path: at, ...body }, true); });
  if (--changesWaiting === 0) load();                // refused: back to what the server has
}
const loads = newestOnly();
async function load() {
  if (dragging) { clearTimeout(load.later); load.later = setTimeout(load, 400); return; }   // after the drag
  const asked = path, fresh = loads();
  const changing = !st || (asked && norm(asked) !== norm(st.path));
  if (changing) setEditorLoading(asked ? "Wczytuję pokaz…" : "Sprawdzam VirtualDJ…");
  const r = await fetch("/editor/state" + (path ? "?path=" + encodeURIComponent(path) : ""), { signal: AbortSignal.timeout(15000) }).catch(() => null);
  const data = await r?.json().catch(() => ({}));
  if (asked !== path || !fresh()) return;
  if (editorBoot) {
    editorBoot = false;
    $("editor-reveal").remove();
    delete $("editorload").dataset.boot;
  }
  if (changing) setEditorLoading("");
  if (!r) { live.online = false; renderHeader(); return flash("Brak połączenia z programem."); }
  if (!r.ok) { st = null; syncPlayer(); renderEmpty(data.error || "Nie ma utworu."); return; }
  if (st && st.path !== data.path) {           // another track: REC is not carried over to it
    selected = null; stylePick = null; secPick = null; armed.clear(); recHeld.clear(); recorded = false;
    rec.punch = rec.section = false; rec.from = 1; rec.to = 9;       // the fragment was of the track before: past the end of this one no key would record
  }
  if (!st || st.path !== data.path || !view) view = fullView(data.bars);
  st = data; path = path || st.path;
  if (demo) stopDemo();
  if (simulated) st.playing_here = true;
  syncPlayer();
  render();
}

const ANALYSIS_LABELS = {
  queued: "Analiza dźwięku w kolejce…", rhythm: "Odczytuję rytm…", energy: "Odczytuję dynamikę utworu…",
  waveform: "Tworzę przebieg dźwięku…",
};
function displayProgress(box, text, analysis = null, active = true) {
  const label = box.querySelector("[role=status]"), bar = box.querySelector("progress");
  const { completed, total } = analysis || {};
  const counted = Number.isFinite(completed) && Number.isFinite(total) && total > 0;
  const current = counted ? Math.min(total, Math.max(0, completed)) : 0;
  const message = counted ? `${text.replace(/…$/, "")} · ${Math.floor(current / total * 100)}%` : text;
  if (label.textContent !== message) label.textContent = message;
  if (counted) {
    bar.max = total;
    if (!bar.hasAttribute("value") || bar.value !== current) bar.value = current;
  } else {
    bar.removeAttribute("value");
  }
  bar.hidden = !active;
  box.hidden = !text;
}
function setEditorLoading(text) {
  displayProgress($("editorload"), text);
}

// ---------------------------------------------------------------- whole page
function render() {
  document.body.classList.remove("empty");
  const top = $("insp").scrollTop, was = renderPanel.place;      // while the timeline is redrawn the panel stretches and forgets where it was
  renderHeader(); renderStrip(); renderTimeline(); renderPanel(); renderLive(); showStill();
  if (renderPanel.place === was) $("insp").scrollTop = top;
}
function renderEmpty(error) {
  $("tname").textContent = "Brak utworu"; $("tbpm").textContent = ""; $("tbars").textContent = "";
  $("recbadge").hidden = true; $("agent").hidden = true; $("tl").innerHTML = ""; $("chips").innerHTML = "";
  $("ovnext").hidden = true; $("ovsec").className = "ov ov-sec idle"; $("secname").textContent = ""; $("secmeta").textContent = "";
  document.body.classList.add("empty");
  renderHeader();
  panelKind = "empty";
  $("insp").innerHTML = `<h2>Wybierz utwór</h2>
    <p class="lead">Otwórz utwór z biblioteki lub zacznij od krótkiego pokazu w scenie 3D.</p>
    <div class="secacts"><button class="btn btn-main" id="pickopen">Wybierz utwór</button><button class="btn" id="pickvdj">Utwór z VirtualDJ</button>
      <button class="btn" id="showdemo" type="button" ${scene ? "" : "disabled"}>${demo ? "Zakończ demo" : "Zobacz demo 3D"}</button></div>`;
  $("pickopen").onclick = openLibrary;
  $("pickvdj").onclick = () => { path = null; source = "vdj"; load(); };
  $("showdemo").onclick = () => demo ? stopDemo() : startDemo();
  if (error && !/nic nie gra/.test(error)) flash(error);
}
function renderHeader() {
  if (st) {
    $("tname").textContent = bare(st.name); $("tname").title = st.path;
    $("tbpm").textContent = `${+st.bpm.toFixed(1)} BPM`; $("tbars").textContent = at0(st.bars + 1);
    const recGroups = st.recording.map(n => GROUP_PL[laneOf(n)?.group] || n);
    $("recbadge").hidden = true;   // the REC button says it now
    $("rectext").textContent = "Nagrywasz " + recGroups.join(" i ");
  }
  $("changes").hidden = !(st && st.changed);
  if (st && st.changed) $("changes").textContent = `Zmiany ${changedSince(st.changed)}`;
  renderRecBig();
  const on = deskHere() || !!(st && st.playing_here);
  $("vdj").classList.toggle("on", on && live.online);
  $("vdjtext").textContent = !live.online ? "Brak połączenia z programem"
    : deskOn() ? (live.onAir ? "VirtualDJ gra: światła słuchają VirtualDJ" : deskHere() ? "Gra Edycja"
                 : deskHad ? "Światła u VirtualDJ: klawisz albo spacja je weźmie" : "Edycja łączy się…")
    : !st?.vdj ? "Bez VirtualDJ" : on ? "VirtualDJ gra ten utwór" : live.onAir ? "VirtualDJ gra inny utwór" : "VirtualDJ nic nie gra";
  for (const b of $("source").children) b.setAttribute("aria-pressed", String(b.dataset.source === source));
  for (const id of ["tstart", "tback", "tplay", "tfwd"]) { const b = $(id); b.disabled = !deskOn(); b.dataset.title ??= b.title; b.title = deskOn() ? b.dataset.title : "Żeby posłuchać tutaj, wybierz obok „w Edycji”"; }
  if (savedAt && Date.now() - savedAt > 8000 && !tapes.size()) $("saved").textContent = "";
}

// ---------------------------------------------------------------- status strip
function modeNow() {
  if (soloOn()) return null;
  const all = st.lanes.every(l => l.mute), none = st.lanes.every(l => !l.mute);
  if (!st.auto_mute && all) return "auto";
  if (!st.auto_mute && none) return "hybrid";
  if (st.auto_mute && none) return "manual";
  return null;
}
function renderStrip() {
  const m = modeNow();
  for (const b of $("mode").children) b.setAttribute("aria-pressed", b.dataset.mode === m);
  $("style").innerHTML = st.styles.map(s => `<button data-style="${esc(s)}" aria-pressed="${s === st.style}" style="--sty:${styleColor(s)}"
    title="Kliknij: cały utwór w stylu „${esc(s)}”. Przeciągnij na oś: tylko fragment."><i class="stydot" aria-hidden="true"></i>${esc(s)}</button>`).join("");
  $("presets").setAttribute("aria-pressed", !!preset);
  $("staged-dynamics").checked = !!st.staged_dynamics;
  if (document.activeElement !== $("sense") || !senseHeld) senseShow(Math.round(st.sense * 100));
  if (!contrastHeld) contrastShow(Math.round(st.contrast * 100));
  $("sense").disabled = !st.heard;
  if (st.heard_pending) { clearTimeout(senseShow.t); senseShow.t = setTimeout(load, 2500); }
  for (const b of $("style").children) {
    b.onmousedown = e => dragStyleIn(e, b.dataset.style);
    b.onclick = async () => {
      if (dragStyleIn.dropped) { dragStyleIn.dropped = false; return; }     // it was a drag, not a click
      if (b.dataset.style === st.style) return;
      if (await post("/editor/style", { style: b.dataset.style })) {
        selected = null; flash(`Cały utwór w stylu ${b.dataset.style}. Twoje nagrania${st.style_blocks.length ? " i klocki stylu" : ""} zostały.`, false); load();
      }
    };
  }
  const p = st.proposal;
  $("agent").hidden = !p;
  if (p) {
    $("ptext").textContent = p.note || "Propozycja bez opisu";
    $("ptext").title = (p.note || "") + (p.created ? ` (${p.created.replace("T", " ")})` : "");
    $("ppreview").textContent = st.previewing ? "Wyłącz podgląd" : "Podgląd";
    $("ppreview").setAttribute("aria-pressed", !!st.previewing);
  }
}
for (const b of $("mode").children) b.onclick = async () => {
  const mute = b.dataset.mode === "auto";
  const lanes = Object.fromEntries(st.lanes.map(l => [l.name, { mute, solo: false }]));
  if (await post("/editor/lanes", { lanes, auto_mute: b.dataset.mode === "manual" })) load();
};

// ---------------------------------------------------------------- timeline
const pct = bar => `${barToFrac(view, bar) * 100}%`;
const wid = (a, b) => `${((b - a) / (view.to - view.from)) * 100}%`;
const zoomed = () => view.to - view.from < st.bars - 1e-9;
function setView(v) { view = v; renderTimeline(); }
let axisW = 1000;                                 // px the axis is wide, measured once each time it is drawn
let headInside = true;
let snapStep = +(localStorage.getItem("edytor.grid") ?? 0.25);
if (!GRIDS.some(([v]) => v === snapStep)) snapStep = 0.25;
// Bar under the pointer on any timeline row body (quarter bars; Shift: free).
function barAtPointer(e, body, step = 0.25) {
  const box = body.getBoundingClientRect(), bar = fracToBar(view, (e.clientX - box.left) / box.width);
  return Math.max(1, Math.min(st.bars + 1, e.shiftKey ? bar : snap(bar, step)));
}

// The blocks of one lane, drawn in the order the lights apply them (a later start on top), and over every stretch a
// later block hides of an earlier one a hatched strip: that stretch does not light. Click the strip to take the
// hidden block.
/** Blocks of one lane at the same time: each on a row of its own, so none hides another. */
function ownRows(lane, body, items) {
  const places = sideBySide(items.map(i => ({ ...i, groups: [i.id] }))), most = Math.max(1, ...[...places.values()].map(p => p.rows));
  if (most > 1) lane.style.height = `calc(1.1rem + 1.4rem * ${Math.min(4, most)})`;
  for (const [id, { row: n, rows }] of places) {
    if (rows < 2) continue;
    for (const el of body.querySelectorAll(`.tl-item[data-id="${id}"]`)) placeRow(el, n, rows);
    for (const el of body.querySelectorAll(`.tl-hidden[data-id="${id}"]`)) el.style.bottom = `calc(.2rem + (100% - .4rem) * ${(rows - n - 1) / rows} + 1px)`;
  }
}
function placeRow(el, n, rows) {
  el.style.top = `calc(.2rem + (100% - .4rem) * ${n / rows})`; el.style.bottom = `calc(.2rem + (100% - .4rem) * ${(rows - n - 1) / rows} + 1px)`;
}
function laneItems(body, items, lc, coverable = () => true) {
  const pxPerBar = axisW / (view.to - view.from), els = new Map();
  stackOrder(items).forEach((it, k, all) => {
    const el = itemEl(it, lc, pxPerBar), left = Math.max(it.start, view.from);
    // Its name begins where the block is seen: past the view's edge and past a short block lying on its beginning.
    const seen = Math.max(left, ...all.slice(k + 1).filter(o => o.start <= left + 0.02 && o.end < it.end).map(o => o.end));
    if (el.style.width) nameFrom(el, it.start, seen, pxPerBar);
    els.set(it.id, el); body.append(el);
  });
  const byId = new Map(items.map(i => [i.id, i]));
  for (const c of coveredParts(items.filter(coverable))) {
    if (c.to < view.from || c.from > view.to) continue;
    const it = byId.get(c.id), band = document.createElement("div");
    band.className = "tl-hidden"; band.dataset.id = c.id; band.style.left = pct(c.from); band.style.width = wid(c.from, c.to);
    if (lc) band.style.setProperty("--lc", `var(--${lc})`);
    band.title = `Pod spodem: ${it.label}, ${at1(c.from)}–${at1(c.to)}. Tu nie świeci: przykrywa go `
      + "blok zaczęty później na tych samych lampach albo blackout. Kliknij pasek, żeby wziąć ukryty blok.";
    band.onmousedown = e => startDrag(e, it, els.get(it.id));
    body.append(band);
  }
}
function ghost(body) {                              // drawn with the sound, see drawWaves
  const c = document.createElement("canvas"); c.className = "tl-ghost"; body.append(c);
}
function row(cls, headHtml) {
  const r = document.createElement("div"); r.className = "tl-row " + cls;
  const h = document.createElement("div"); h.className = "tl-head"; h.innerHTML = headHtml || "";
  const b = document.createElement("div"); b.className = "tl-body";
  r.append(h, b); $("tl").append(r);
  return { r, h, b };
}
function msButtons(h, buttons) {
  const box = document.createElement("div"); box.className = "tl-ms";
  for (const [label, cls, on, title, fn] of buttons) {
    const b = document.createElement("button"); b.textContent = label; b.className = cls; b.title = title;
    b.setAttribute("aria-label", title); b.setAttribute("aria-pressed", !!on); b.onclick = fn; box.append(b);
  }
  h.append(box);
}
// Zoomed in, a block (or a part) that begins before the view has its name at the left edge of what you see.
function nameFrom(el, start, seen, pxPerBar) {
  if (seen > start) el.style.paddingLeft = `calc(${Math.round((seen - start) * pxPerBar)}px + .6rem)`;
}
const nameInView = (el, start, pxPerBar) => nameFrom(el, start, view.from, pxPerBar);
// A block as long as it really is; only under 6 px wide (zoom in) it becomes a thin mark, under 46 px it has no label.
function itemEl(it, lc, pxPerBar) {
  const el = document.createElement("div");
  const px = (it.end - it.start) * pxPerBar, short = px < 6;
  el.className = "tl-item " + (short ? "it-mark" + (it.effect === "strobe" ? " strobe" : "") : it.layer === "auto" ? "it-auto" : "it-rec")
    + (!short && px < 46 ? " narrow" : "") + (it.solo ? " solo" : "") + (chosen().includes(it.id) ? " sel" : "");
  el.dataset.id = it.id;
  if (it.layer !== "auto") el.dataset.own = "";
  el.style.left = pct(it.start);
  if (!short) el.style.width = wid(it.start, it.end);
  if (lc) el.style.setProperty("--lc", `var(--${lc})`);
  el.title = `${it.label}, ${at1(it.start)}–${at1(it.end)}`;
  if (it.director_scope) {
    el.innerHTML = short ? "" : `<span>${esc(it.label)}</span>`;
    el.classList.add("director-scoped");
    el.title += " · korekta odcinka";
    return el;
  }
  if (!short) {
    const sw = it.effect === "palette" && (swatchOf(it.label) || it.swatch);
    el.innerHTML = (sw ? `<i class="sw">${sw.map(c => `<s style="background:${esc(c)}"></s>`).join("")}</i>` : "") + (sw && px < 84 ? "" : `<span>${esc(it.label)}</span>`);    // no room for the name: the colours alone, not a cut letter
  }
  if (it.effect === "fade" && !short) fadeEl(el, it, px);
  else if (it.curve && !short) el.insertAdjacentHTML("beforeend", `<svg class="cv" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><polyline vector-effect="non-scaling-stroke" points="${curvePoly(it.curve)}"/></svg>`);
  el.oncontextmenu = e => {                          // the right button: this block's strength curve
    e.preventDefault();
    if (tool === "cut") return;
    pick([it.id]); stillAt = null; render(); renderPanel(true);
    $("curvecard")?.scrollIntoView({ block: "center" });
  };
  el.onmousedown = e => startDrag(e, it, el);
  el.onmousemove = e => { if (tool === "cut" || e.altKey) razorLine(e, it, el); else { $("tlcut")?.remove(); itemCursor(e, el); } };
  el.onmouseleave = () => $("tlcut")?.remove();
  return el;
}
// A "Jasność" block: its brightness drawn as a slope, a diamond at its start and one at its end (drag them up and
// down). Under 60 px wide there is no room for the diamonds: zoom in or use the panel.
function fadeEl(el, it, px) {
  el.classList.add("fade");
  el.insertAdjacentHTML("afterbegin", `<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><polygon/><line vector-effect="non-scaling-stroke"/></svg>`);
  if (px >= 60 && !it.curve) for (const which of ["from", "to"]) {
    const h = document.createElement("i"); h.className = `fd fd-${which}`;
    h.title = `${which === "from" ? "Początek" : "Koniec"}: przeciągnij w górę albo w dół (Shift: co 1%)`;
    h.onmousedown = e => { if (tool !== "cut" && !e.altKey) dragLevel(e, it, el, which); };
    el.append(h);
  }
  drawFade(el, it.from, it.to);
  if (it.curve) {
    el.querySelector("polygon").setAttribute("points", `0,100 ${curvePoly(it.curve)} 100,100`);
    el.querySelector("line").remove(); el.querySelector("span").textContent = "krzywa";
  }
}
const curvePoly = points => points.map(([x, y]) => `${x * 100},${100 - y * 100}`).join(" ");
function drawFade(el, from, to) {
  const a = 100 - from * 100, b = 100 - to * 100, l = el.querySelector("line");
  el.querySelector("polygon").setAttribute("points", `0,100 0,${a} 100,${b} 100,100`);
  for (const [k, v] of [["x1", 0], ["y1", a], ["x2", 100], ["y2", b]]) l.setAttribute(k, v);
  // the numbers go to the corner the slope leaves free
  el.classList.toggle("up", to > from); el.querySelector("span").textContent = `${Math.round(from * 100)}–${Math.round(to * 100)}%`;
  el.querySelector(".fd-from")?.style.setProperty("--y", a / 100); el.querySelector(".fd-to")?.style.setProperty("--y", b / 100);
}

// ---------------------------------------------------------------- the sound picture
// Detailed: 150 values a second in three bands, read once per track (/editor/wave). Until it is there, the
// coarse loudness of the analysis. One picture: bass under the line, the rest above it (waveform.js).
const waves = new Map();                          // path -> prepare(...) | "pending" | null
const waveCanvas = document.createElement("canvas");
waveCanvas.className = "wave-image";
waveCanvas.setAttribute("aria-hidden", "true");
let lastWaveFrame;
function waveFor(p) {
  if (!p || waves.has(p)) return waves.get(p);
  waves.set(p, "pending");
  fetch("/editor/wave?path=" + encodeURIComponent(p)).then(r => r.ok ? r.json() : null).then(d => {
    const w = d && d.wave;
    const bytes = b => Uint8Array.from(atob(b), ch => ch.charCodeAt(0));
    const display = w?.display;
    waves.set(p, w ? prepare({ rate: w.rate, n: w.n, peak: w.peak ? bytes(w.peak) : undefined,
      low: bytes(w.low), mid: bytes(w.mid), high: bytes(w.high),
      display: display && { low: bytes(display.low), mid: bytes(display.mid), high: bytes(display.high),
        transient: display.transient ? bytes(display.transient) : undefined } }) : null);
  }).catch(() => waves.set(p, null)).finally(() => {
    waveStatuses.delete(p);
    if (st?.path === p && !dragging) { updateWaveRow(); drawWaves(); }
  });
  return "pending";
}
const waveStatuses = new Map();
async function pollWaveStatus(path) {
  const status = { analysis: null };
  waveStatuses.set(path, status);
  while (st?.path === path && waves.get(path) === "pending") {
    await new Promise(resolve => setTimeout(resolve, 750));
    if (st?.path !== path || waves.get(path) !== "pending") break;
    const url = "/editor/wave/status?path=" + encodeURIComponent(path);
    const response = await fetch(url, { signal: AbortSignal.timeout(6000) }).catch(() => null);
    if (!response?.ok) break;
    const data = await response.json().catch(() => null);
    status.analysis = data?.analysis || data;
    if (st?.path === path && waves.get(path) === "pending") updateWaveRow();
    if (["ready", "unavailable"].includes(status.analysis?.phase)) break;
  }
  if (st?.path !== path && waveStatuses.get(path) === status) waveStatuses.delete(path);
}
function drawWaves() {
  const all = [...document.querySelectorAll(".tl-wave canvas, canvas.tl-ghost")], close = axisW / (view.to - view.from) >= GHOST_PX;
  const draw = all.filter(c => close || !c.matches(".tl-ghost")).map(c => [c, c.clientWidth, c.clientHeight]);   // all sizes first: one layout, not one for each
  for (const [c, W, H] of draw) c.matches(".tl-ghost") ? drawGhost(c, W, H) : drawWave(c, W, H, st.energy);
}
// One drawing a frame, however often the timeline is redrawn in it.
const drawSoon = () => { drawSoon.on ||= requestAnimationFrame(() => { drawSoon.on = 0; if (st) drawWaves(); }); };
function canvasOf(c, W, H) {
  const dpr = window.devicePixelRatio || 1;
  if (!W || !H) return null;
  c.width = Math.round(W * dpr); c.height = Math.round(H * dpr);
  const g = c.getContext("2d"); g.scale(dpr, dpr);
  return { g, W, H, dpr };
}
// Subdivisions are optional editing guides. Phrases, bars and beats describe the music itself.
function musicalMarks(w) {
  const pxBar = w / (view.to - view.from), last = Math.min(view.to, st.bars + 1);
  const every = pxBar >= 44 ? .25 : pxBar >= 15 ? 1 : pxBar >= 4 ? 4 : 16;
  const marks = [];
  let first = 1 + Math.ceil((Math.max(1, view.from) - 1) / every - 1e-8) * every;
  if (first < view.from) first += every;
  for (let bar = first; bar <= last; bar += every) {
    marks.push([bar, (bar - 1) % 4 === 0 ? "phrase" : Number.isInteger(bar) ? "bar" : "beat"]);
  }
  return marks;
}
function beatLines(g, W, H) {
  for (const [bar, kind] of musicalMarks(W)) {
    const x = Math.round(barToFrac(view, bar) * W);
    g.fillStyle = kind === "phrase" ? "#0b0d1090" : kind === "bar" ? "#0b0d1058" : "#0b0d1030";
    g.fillRect(x, 0, 1, H);
  }
}
function drawWave(c, W, H, e) {
  if (!W || !H) return;
  const w = waveFor(st.path), from = barToSec(view.from), to = barToSec(view.to);
  const frame = [w, W, H, window.devicePixelRatio || 1, from, to, view.from, view.to, st.bars];
  const detailed = w && w !== "pending";
  if (detailed && lastWaveFrame?.every((value, i) => value === frame[i])) return;
  const k = canvasOf(c, W, H); if (!k) return;
  const { g } = k;
  lastWaveFrame = detailed ? frame : null;
  if (detailed) {
    const image = g.createImageData(c.width, c.height);
    paint(image.data, columns(w, from, to, c.width), c.width, c.height);
    g.putImageData(image, 0, 0);
    return beatLines(g, W, H);
  }
  if (!e) return;
  const n = e.rms.length, mid = H / 2;           // the coarse picture until the detailed one is read
  const bx = i => barToFrac(view, 1 + i * e.step) * W, bw = Math.max(1, (e.step / (view.to - view.from)) * W);
  g.fillStyle = "#3f5f8f";
  for (let i = 0; i < n; i++) { const h = Math.min(1, e.rms[i]) * (mid - 1); g.fillRect(bx(i), mid - h, Math.max(1, bw - 1), 2 * h); }
  beatLines(g, W, H);
}
// Close up: the kicks, faint behind the blocks of every lane, so you see what a block lands on. From afar they would
// only be noise under the blocks. Drawn once for all the lanes.
const GHOST_PX = 60;                              // a bar this wide or wider
function drawGhost(c, W, H) {
  const k = canvasOf(c, W, H); if (!k) return;
  const { g, dpr } = k, w = waves.get(st.path);
  if (!w || w === "pending") return;
  const key = `${st.path}|${view.from}|${view.to}|${W}|${dpr}`;
  if (drawGhost.key !== key) {
    const s = drawGhost.shape = document.createElement("canvas"); s.width = W; s.height = 100; drawGhost.key = key;
    const cols = columns(w, barToSec(view.from), barToSec(view.to), W), q = s.getContext("2d");
    q.fillStyle = "rgba(61,139,255,.2)"; q.beginPath(); q.moveTo(0, 100);
    for (let x = 0; x < W; x++) q.lineTo(x + 0.5, 100 - 100 * cols.lowPeak[x]);
    q.lineTo(W, 100); q.fill();
  }
  g.drawImage(drawGhost.shape, 0, 0, W, H);
}

const WAVE_CUE = { hit: 1, strobe: 2, laser: 3, blackout: 4 };
function updateWaveRow() {
  const row = $("wave-row");
  if (!row || !st) return;
  const raw = waves.get(st.path), detailed = raw && raw !== "pending";
  row.classList.add("hybrid");                     // the narrow strip of cues above the sound
  const swatch = (name, c, cls = "") => `<span><i class="${cls}" style="--c:${c}" aria-hidden="true"></i>${name}</span>`;
  row.querySelector(".wkey").innerHTML = detailed
    ? swatch("bas", WAVE.low) + swatch("środek", WAVE.mid) + swatch("góra", WAVE.high) + swatch("uderzenia", WAVE.accent)
    : st.energy ? "Głośność" : "";
  drawWaveRail(row.querySelector(".wave-rail"));
  row.querySelector(".wkey").title = detailed
    ? "Pod linią bas i stopa (do 250 Hz). Nad linią środek: wokal i synthy, a na nim góra: hi-haty i werble (od 2,5 kHz). Białe czubki to uderzenia. Na pasku u góry: różowe romby to Twoje i automatyczne akcenty, fioletowe kreski to wyciszenia w muzyce."
    : st.energy ? "Przybliżony poziom dźwięku, bez rozbicia na pasma." : "";
  row.querySelector(".wave-image").hidden = !detailed && !st.energy;
  const wait = row.querySelector(".wait");
  if (raw === "pending" && !waveStatuses.has(st.path)) pollWaveStatus(st.path);
  const wave = waveStatuses.get(st.path)?.analysis;
  const analysis = wave?.phase === "waveform" || !ANALYSIS_LABELS[st.analysis?.phase] ? wave || st.analysis : st.analysis;
  const label = ANALYSIS_LABELS[analysis?.phase];
  const pending = Boolean(label || (!detailed && (raw === "pending" || st.energy_pending)));
  const noWave = !detailed && !st.energy;
  const message = pending ? label || "Wczytuję przebieg dźwięku…"
    : noWave ? "Przebieg dźwięku jest niedostępny." : "";
  wait.classList.toggle("over-wave", Boolean(detailed || st.energy));
  displayProgress(wait, message, label ? analysis : null, pending);
}

function drawWaveRail(rail) {
  const px = axisW / (view.to - view.from), visible = bar => bar >= view.from && bar <= view.to;
  const cues = [];
  for (const s of st.sections) if (s.kind === "drop" && visible(s.start_bar)) {
    cues.push({ bar: s.start_bar, score: 5, label: "Drop" });
  }
  for (const item of st.items) if (Object.hasOwn(WAVE_CUE, item.effect) && visible(item.start)) {
    const automatic = item.layer === "auto";
    const lane = laneOf(item.lane);
    if (automatic && (st.auto_mute || (item.effect === "hit" && px < 44)) || lane && silenced(lane)) continue;
    cues.push({ bar: item.start, score: WAVE_CUE[item.effect] + (automatic ? 0 : 1), label: item.label });
  }
  cues.sort((a, b) => a.bar - b.bar || b.score - a.score);
  const sparse = [];
  for (const candidate of cues) {
    const prev = sparse.at(-1);
    if (!prev || (candidate.bar - prev.bar) * px >= 12) sparse.push(candidate);
    else if (candidate.score > prev.score) sparse[sparse.length - 1] = candidate;
  }
  rail.replaceChildren();
  for (const [a, b] of st.wave_stops || []) {
    if (b <= view.from || a >= view.to) continue;
    const start = Math.max(a, view.from), end = Math.min(b, view.to);
    const dip = document.createElement("i");
    dip.className = "wave-dip";
    dip.title = `Wyciszenie audio · ${at1(a)}–${at1(b)}`;
    dip.style.left = pct(start);
    dip.style.width = wid(start, end);
    rail.append(dip);
  }
  for (const cue of sparse) {
    const mark = document.createElement("i");
    mark.className = "wave-mark";
    mark.title = `${cue.label} · ${at1(cue.bar)}`;
    mark.style.left = pct(cue.bar);
    rail.append(mark);
  }
}

function renderTimeline() {
  const tl = $("tl"); tl.innerHTML = "";
  const ruler = row("tl-ruler", `<div class="tl-zoom" role="group" aria-label="Przybliżenie osi">
      <button id="zoomout" aria-label="Oddal oś" title="Oddal (Ctrl + kółko)">−</button>
      <button id="zoomin" aria-label="Przybliż oś" title="Przybliż (Ctrl + kółko)">+</button>
      <small title="Ile muzyki widać na osi">${zoomed() ? clockLen(view.to - view.from) : "całość"}</small></div>`);
  const anchor = () => hereNow() && live.bar >= view.from && live.bar <= view.to ? live.bar : (view.from + view.to) / 2;
  const zoomBy = (f, id) => { setView(zoomAt(view, f, anchor(), st.bars)); const b = $(id); (b.disabled ? $("zoomin") : b).focus(); };
  ruler.h.querySelector("#zoomout").onclick = () => zoomBy(1.6, "zoomout");
  ruler.h.querySelector("#zoomin").onclick = () => zoomBy(1 / 1.6, "zoomin");
  ruler.h.querySelector("#zoomout").disabled = !zoomed();
  ruler.h.querySelector(".tl-zoom").insertAdjacentHTML("beforeend", `<span class="undo">
      <button id="tlundo" aria-label="Cofnij" title="Cofnij (Ctrl+Z)" ${st.can_undo ? "" : "disabled"}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5 4 9l4 4M4 9h10a5 5 0 0 1 0 10h-3"/></svg></button>
      <button id="tlredo" aria-label="Ponów" title="Ponów (Ctrl+Y)" ${st.can_redo ? "" : "disabled"}><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m16 5 4 4-4 4M20 9H10a5 5 0 0 0 0 10h3"/></svg></button></span>`);
  ruler.h.querySelector("#tlundo").onclick = undo;
  ruler.h.querySelector("#tlredo").onclick = redo;
  const W = axisW = ruler.b.clientWidth || 1000;
  const marks = musicalMarks(W);
  for (const [bar, kind] of marks) {
    const m = document.createElement("i"); m.className = `tl-barmark ${kind}`; m.style.left = pct(bar); ruler.b.append(m);
  }
  for (const k of timeTicks(view, st, W)) {
    if (barToFrac(view, k.bar) * W > W - 44) continue;             // it would be cut off at the end
    const t = document.createElement("div"); t.className = "tl-tick"; t.style.left = pct(k.bar);
    t.innerHTML = `<b>${k.label}</b>`; ruler.b.append(t);
  }
  const secs = row("tl-sections", "<span>Sekcje</span>");
  const nowSec = hereNow() ? sectionAt(live.bar) : null;
  for (const s of st.sections) {
    const b = document.createElement("button");
    b.className = "tl-sec" + (s === nowSec ? " now" : "") + (secPick === s.start_bar ? " picked" : "");
    b.style.left = pct(s.start_bar); b.style.width = wid(s.start_bar, s.end_bar); b.style.setProperty("--c", `var(--sec-${s.kind})`);
    b.innerHTML = `<span>${KIND[s.kind] || esc(s.kind)}</span>`; nameInView(b, s.start_bar, axisW / (view.to - view.from));
    b.title = `${KIND[s.kind] || s.kind}, ${at0(s.start_bar)}–${at0(s.end_bar)}. `
      + "Prawy klik: podziel, scal, zmień rodzaj.";
    b.setAttribute("aria-pressed", secPick === s.start_bar);
    b.dataset.i = st.sections.indexOf(s);
    b.onclick = () => pickSection(s.start_bar);
    b.oncontextmenu = e => { e.preventDefault(); openSecMenu(e, st.sections.indexOf(s), barAtPointer(e, secs.b, 1)); };
    secs.b.append(b);
  }
  st.sections.forEach((s, i) => {                  // the boundaries between parts: drag them
    if (i === 0) return;
    const edge = document.createElement("div"); edge.className = "tl-edge"; edge.style.left = pct(s.start_bar);
    edge.title = "Przeciągnij granicę części (Shift: większymi krokami). Twoje nagrania zostają.";
    edge.onmousedown = e => dragBoundary(e, i, secs.b, edge);
    edge.oncontextmenu = e => { e.preventDefault(); openSecMenu(e, i, barAtPointer(e, secs.b, 1)); };
    secs.b.append(edge);
  });
  const wave = row("tl-wave",
    `<div class="wlabel"><span>Dźwięk</span></div><small class="wkey" aria-label="Legenda"></small>`);
  wave.r.id = "wave-row";
  wave.b.innerHTML = `<div class="wave-rail" aria-hidden="true"></div><div class="wait editor-progress" hidden>
    <span role="status"></span><progress aria-label="Analiza dźwięku"></progress></div>`;
  wave.b.prepend(waveCanvas);
  // Clicking the ruler or the sound shows the show at that bar on the stage (only while VirtualDJ doesn't play it).
  for (const body of [ruler.b, wave.b]) {
    body.onclick = e => {
      const bar = Math.min(st.bars, barAtPointer(e, body));
      if (deskOn()) return seekBar(bar);              // Edycja plays: jump there (and keep playing if it played)
      if (!stillMode() || simulated) return;
      stillAt = bar;
      renderLive(); showStill();
    };
    body.onmousemove = e => {                         // "1:17.3" under the pointer
      const bar = barAtPointer(e, body, 1e-9), tip = $("tltip");
      tip.textContent = at1(bar);
      tip.style.left = `${e.clientX - $("tlover").getBoundingClientRect().left}px`; tip.hidden = false;
    };
    body.onmouseleave = () => { $("tltip").hidden = true; };
  }
  waveFor(st.path);
  updateWaveRow();
  if (st.energy_pending) { clearTimeout(renderTimeline.t); renderTimeline.t = setTimeout(load, 2500); }
  styleRow();
  const auto = row("tl-lane lc-auto" + (st.auto_mute ? " muted" : ""), "<span>Automat</span>");
  msButtons(auto.h, [["Wycisz", "", st.auto_mute, st.auto_mute ? "Włącz automat" : "Wycisz automat",
    async () => { if (await post("/editor/lanes", { auto_mute: !st.auto_mute })) load(); }]]);
  ghost(auto.b);
  auto.b.onmousedown = e => { if (e.target === auto.b) boxPick(e, auto.b); };
  const stageAuto = st.items.filter(i => i.layer === "auto" && !AUTO_BELOW[i.effect]);
  const pictured = stageAuto.flatMap(i => i.director_scope ? i.director_scope.map(([start, end]) => ({ ...i, start, end })) : [i]);
  const isScene = i => i.effect === "stage_scene", scenes = pictured.filter(isScene);
  laneItems(auto.b, pictured.filter(i => !isScene(i)), "auto", i => i.end - i.start >= 0.5);   // accents are not loops
  // Scenes of the dynamics direction play over the loops, they do not replace them: a strip of their own below, so both names can be read.
  auto.r.classList.toggle("has-scenes", scenes.length > 0);
  laneItems(auto.b, scenes, "auto", () => false);
  for (const it of scenes) for (const el of auto.b.querySelectorAll(`.tl-item[data-id="${it.id}"]`)) el.classList.add("scn");
  for (const it of st.items) if (it.layer === "auto" && it.effect !== "autoloop" && !isScene(it)) auto.b.querySelector(`.tl-item[data-id="${it.id}"]`)?.classList.add("acc");    // flashes and strobes below the loops, never on them
  hitMarks(auto.b);
  for (const it of st.items.filter(i => i.solo)) {   // where a solo block keeps the automation off its lamps
    if (it.end < view.from || it.start > view.to || st.auto_mute || (laneOf(it.lane) && silenced(laneOf(it.lane)))) continue;
    const off = document.createElement("div"); off.className = "tl-autooff"; off.style.left = pct(it.start); off.style.width = wid(it.start, it.end);
    off.title = `Tu automat nie rusza ${laneOf(it.lane)?.group === "par_colors" ? "PAR-ów" : "głów"}: blok solo „${it.label}”.`;
    auto.b.append(off);
  }

  for (const lane of st.lanes) {
    const isArmed = armed.has(lane.name), g = lane.group;
    if (g === "fade") { fadeLane(lane); continue; }
    if (g === "home") { homeLane(lane); continue; }
    const r = row(`tl-lane lc-${g}` + (silenced(lane) ? " muted" : "") + (isArmed ? " tl-armed" : ""),
      `<span title="${esc(lane.name)}">${GROUP_TITLE[g] || esc(lane.name)}</span>${laneTwin(lane) ? `<small>${esc(lane.name)}</small>` : ""}`);
    msButtons(r.h, [
      ...(!GROUP_TITLE[g] ? [] : [["●", "arm", isArmed, isArmed ? `Nie nagrywaj już na: ${lane.name}` : `Nagrywaj na: ${lane.name}`, () => toggleArm(lane.name)]]),
      ...(g !== "fx" ? [] : [["+UV", "add", false, "Dodaj UV od miejsca, w którym jesteś", () => addFx("uv")], ["+Dym", "add", false, "Dodaj dym przed najbliższym dropem", () => addFx("fog")]]),    // no keys record on the agent's or an imported lane
      ["Wycisz", "", lane.mute, lane.mute ? `${laneTitle(lane)}: ścieżka wyciszona. Kliknij, żeby grała` : `Wycisz: ${laneTitle(lane)}`, async () => { if (await post("/editor/lanes", { lanes: { [lane.name]: { mute: !lane.mute } } })) load(); }],
      ["Solo", "", lane.solo, `Graj tylko: ${laneTitle(lane)}`, async () => { if (await post("/editor/lanes", { lanes: { [lane.name]: { solo: !lane.solo } } })) load(); }],
    ]);
    const mine = st.items.filter(i => i.lane === lane.name);
    ghost(r.b);
    r.b.onmousedown = e => { if (e.target === r.b) boxPick(e, r.b); };
    autoBelow(r.b, g);
    laneItems(r.b, mine, g);
    ownRows(r.r, r.b, mine);
    if (!mine.length && !r.b.querySelector(".home-auto")) {
      const e = document.createElement("span"); e.className = "tl-empty";
      // Ready to record: always said. Otherwise once, while the track has no block of yours; later only under the mouse.
      if (isArmed || !st.items.some(i => i.layer !== "auto") && !document.querySelector(".tl-empty.show")) e.classList.add("show");
      e.textContent = isArmed ? "Gotowa do nagrania: puść muzykę i wciskaj klawisze" : "Pusto. Kliknij ●, puść muzykę i wciskaj klawisze";
      r.b.append(e);
    }
  }
  const over = document.createElement("div"); over.className = "tl-over"; over.id = "tlover";
  for (const [bar, kind] of marks) {
    if (bar <= view.from || kind === "beat") continue;       // beats cover only the waveform at everyday zoom
    const g = document.createElement("div"); g.className = `tl-grid${kind === "phrase" ? " strong" : ""}`; g.style.left = pct(bar); over.append(g);
  }
  const fine = fineGrid(snapStep, axisW / (view.to - view.from));
  if (fine) for (let bar = snap(Math.max(1, view.from), fine); bar <= Math.min(view.to, st.bars + 1); bar += fine) {
    if (bar <= view.from || Math.abs(bar - Math.round(bar)) < 1e-6) continue;
    const g = document.createElement("div"); g.className = "tl-grid fine" + (Math.abs(bar * 4 - Math.round(bar * 4)) < 1e-6 ? " beat" : ""); g.style.left = pct(bar); over.append(g);
  }
  for (const [a, b] of [[view.from, 1], [st.bars + 1, view.to]]) if (b > a) {      // past the ends of the track
    const out = document.createElement("div"); out.className = "tl-outside"; out.style.left = pct(a); out.style.width = wid(a, b); over.append(out);
  }
  const band = document.createElement("div"); band.className = "tl-punch"; band.id = "punchband"; over.append(band);
  const ph = document.createElement("div"); ph.className = "tl-play"; ph.id = "playhead";
  ph.innerHTML = `<span title="Przeciągnij, żeby przewinąć (Shift: bez przyciągania)"></span>`; over.append(ph);
  ph.firstChild.onmousedown = grabHead;
  const tip = document.createElement("div"); tip.className = "tl-tip"; tip.id = "tltip"; tip.hidden = true; over.append(tip);
  tl.parentElement.querySelector("#tlover")?.remove();
  tl.parentElement.append(over);
  placePunch(); placeHead(); renderBar(); renderTools(); drawSoon();
}
// ---------------------------------------------------------------- the slider under the timeline
// The coloured strip is the whole track; the bright frame is the part you see. Drag the frame to scroll, its ends to
// zoom, click beside it to jump there.
function renderBar() {
  const box = $("tlbar"), w = box.clientWidth; if (!w || !view) return;
  const t = barThumb(view, st.bars, w), span = view.to - view.from, pad = spare(span, st.bars);
  const at = bar => (bar - 1 + pad) / (st.bars + 2 * pad) * 100;
  $("tlbarmap").style.background = `linear-gradient(90deg, transparent ${at(1)}%, ${st.sections.map(s =>
    `var(--sec-${s.kind}) ${at(s.start_bar)}% ${at(s.end_bar)}%`).join(", ")}, transparent ${at(st.bars + 1)}%)`;
  const thumb = $("tlthumb");
  thumb.style.left = `${t.left}px`; thumb.style.width = `${t.width}px`;
  box.classList.toggle("whole", !zoomed());
  thumb.setAttribute("aria-valuemin", 1); thumb.setAttribute("aria-valuemax", st.bars); thumb.setAttribute("aria-valuenow", Math.max(1, Math.floor(view.from)));
  thumb.setAttribute("aria-valuetext", zoomed() ? `${at0(Math.max(1, view.from))}–${at0(Math.min(st.bars + 1, view.to))}` : "cały utwór");
}
$("tlbar").onmousedown = e => {
  if (e.button !== 0 || !st || dragging) return;
  e.preventDefault(); $("tlthumb").focus({ preventScroll: true });
  const box = $("tlbar").getBoundingClientRect(), side = e.target.dataset.side, x0 = e.clientX;
  let was = view, t = barThumb(view, st.bars, box.width);
  if (!side && e.target !== $("tlthumb")) {          // beside the frame: its middle goes there
    if (!zoomed()) return;
    setView(thumbPan(view, x0 - box.left - t.width / 2, st.bars, box.width));
    was = view; t = barThumb(view, st.bars, box.width);
  }
  let next = null;
  const draw = () => { if (next) { const v = next; next = null; setView(v); } };
  followMouse(ev => {
    const dx = ev.clientX - x0;
    const v = side ? zoomAt(was, Math.exp((side === "from" ? -dx : dx) / 90), side === "from" ? was.to : was.from, st.bars)
      : thumbPan(was, t.left + dx, st.bars, box.width);
    if (!next) requestAnimationFrame(draw);
    next = v;
  }, (ev, cancelled) => { next = null; if (cancelled) setView(was); });
};
$("tlthumb").onkeydown = e => {
  const by = { ArrowLeft: -0.1, ArrowRight: 0.1, PageUp: -0.9, PageDown: 0.9, Home: -1e9, End: 1e9 }[e.key];
  if (!by || !st) return;
  e.preventDefault(); e.stopPropagation();           // the arrows here scroll; they do not move the selected block
  setView(pan(view, by * (view.to - view.from), st.bars));
};

// ---------------------------------------------------------------- the tools above the timeline
let tool = "pick";                                // "pick" (choose, drag, trim) | "cut" (scissors: a click cuts)
function setTool(name) {
  tool = name;
  document.body.classList.toggle("cutting", tool === "cut");
  $("tlcut")?.remove();
  renderTools();
}
function renderTools() {
  $("toolpick").setAttribute("aria-pressed", String(tool === "pick")); $("toolcut").setAttribute("aria-pressed", String(tool === "cut"));
  const n = st ? chosen().length : 0, own = st ? mineOnly(chosen()).length : 0;
  $("toolcopy").disabled = !own; $("toolpaste").disabled = !st?.clipboard; $("tooldel").disabled = !n && !(st && styleBlock());
  $("toolshow").disabled = !n;
  if ($("toolgrid").value !== String(snapStep)) $("toolgrid").value = String(snapStep);
}
$("toolgrid").innerHTML = GRIDS.map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
$("toolgrid").onchange = e => { snapStep = +e.target.value; localStorage.setItem("edytor.grid", snapStep); e.target.blur(); if (st) renderTimeline(); };
for (const [id, fn] of [["toolpick", () => setTool("pick")], ["toolcut", () => setTool(tool === "cut" ? "pick" : "cut")],
  ["toolhead", () => trimBlocks("start")], ["tooltail", () => trimBlocks("end")], ["toolcopy", () => copyPicked()], ["toolpaste", () => pasteBlocks()],
  ["tooldel", () => selected !== null ? deleteSelected() : deleteStyle()], ["toolshow", showPicked]])
  $(id).onclick = () => { $(id).blur(); if (st) fn(); };
// The selected blocks in the middle of the timeline.
function showPicked() {
  const items = st.items.filter(i => chosen().includes(i.id));
  if (items.length) setView(centred({ start: Math.min(...items.map(i => i.start)), end: Math.max(...items.map(i => i.end)) }, st.bars));
}
// The bar the scissors would cut this block at: the playhead when you point close to it, the grid, with Shift exactly there.
function razorBar(e, item, body) {
  const box = body.getBoundingClientRect(), perPx = (view.to - view.from) / box.width, bar = view.from + (e.clientX - box.left) * perPx;
  if (e.shiftKey) return cutBar(item, bar, 0);
  const head = hereNow() ? (live.playing ? null : live.bar) : stillAt;
  if (head && Math.abs(head - bar) < SNAP_PX * perPx && cutBar(item, head, 0) === +head.toFixed(6)) return +head.toFixed(6);
  return cutBar(item, bar, snapStep);
}
function razorLine(e, item, el) {
  const at = razorBar(e, item, el.parentElement);
  let line = $("tlcut");
  if (at === null) return line?.remove();
  if (!line) { line = document.createElement("div"); line.id = "tlcut"; line.className = "tl-cut"; $("tlover").append(line); }
  line.style.left = pct(at);
  const row = el.getBoundingClientRect(), over = $("tlover").getBoundingClientRect();
  line.style.top = `${row.top - over.top - 4}px`; line.style.height = `${row.height + 8}px`;
}
async function razor(e, item, el) {
  const at = razorBar(e, item, el.parentElement);
  if (at === null) return flash("Ten klocek jest już najkrótszy, jaki może być (1/64 taktu).");
  const done = await post("/editor/items/split", { ids: [item.id], at });
  if (!done) return;
  $("tlcut")?.remove();
  pick(done.ids); await load();
  flash(`Przecięte w ${at1(at)}. Zaznaczona jest druga część: Delete ją usuwa.`
    + (item.layer === "auto" ? " To klocek automatu: przeliczenie utworu ułoży go od nowa." : ""), false);
}
// Cut off what the selected blocks (none selected: every block of yours there) have before or after the playhead.
async function trimBlocks(side) {
  const at = hereNow() ? live.bar : stillAt;
  if (!at) return flash("Kliknij na osi czasu miejsce, do którego uciąć, i powtórz.");
  const ids = chosen(), done = await post("/editor/items/trim", { ids: ids.length ? ids : null, at: +at.toFixed(6), side });
  if (!done) return;
  pick(done.ids); await load();
  flash(`Ucięty ${side === "start" ? "początek" : "koniec"}: ${klocki(done.ids.length)}, w ${at1(at)}.` + (done.skipped ? ` Bez ${done.skipped}: ${done.why}.` : ""), !!done.skipped);
}
const lengthRow = len => `<div class="lens"><span>Długość</span><div class="seg" role="group" aria-label="Długość w taktach">${LENGTHS.map(([v, l]) =>
  `<button data-len="${v}" aria-pressed="${len !== null && Math.abs(v - len) < 1e-4}">${l}</button>`).join("")}</div><small>taktu</small></div>`;
function wireLengths(insp) {
  for (const b of insp.querySelectorAll("[data-len]")) b.onclick = async () => { if (await post("/editor/items/length", { ids: chosen(), bars: +b.dataset.len })) load(); };
}
// ---------------------------------------------------------------- styles on the timeline
// A style block makes the automation play in another style between two bars; outside the blocks it plays in the style
// of the whole track. Drag a style from the strip onto the timeline, then its edges; blocks land on whole bars and
// catch the edges of the parts. What a block covers of another one is cut away.
const STYLE_COLORS = { bigroom: "#6ea8ff", techno: "#e0605f", disco: "#f2b544", "mój": "#56c7bb", spokojny: "#8fb7d9", "ostry meksyk": "#ff7a3d" };
const styleColor = name => STYLE_COLORS[name] || `hsl(${[...name].reduce((n, c) => (n * 31 + c.charCodeAt(0)) % 360, 7)} 55% 66%)`;
const styleBlock = () => stylePick === null ? null : st.style_blocks.find(b => b.start_bar === stylePick) || null;
const styleTargets = not => [...st.sections.flatMap(s => [s.start_bar, s.end_bar]), ...st.style_blocks.filter(b => b !== not).flatMap(b => [b.start_bar, b.end_bar])];
const stylesIn = (a, b) => [...new Set([...st.style_blocks.filter(x => x.start_bar < b && x.end_bar > a).map(x => x.style),
  ...(styleGaps(st.style_blocks, st.bars).some(g => g.start < b && g.end > a) ? [st.style] : [])])];
const barsText = (a, b) => `${at0(a)}–${at0(b)}`;
async function putStyle(body) {
  const ok = await post("/editor/style-block", body);
  if (ok) { pick([]); secPick = null; disarm(); stylePick = body.start; }
  await load();
  return ok;
}
async function deleteStyle() {
  const b = styleBlock();
  if (b && await post("/editor/style-block/delete", { start: b.start_bar })) { stylePick = null; flash(`Usunięty. Tu gra znowu styl całego utworu: ${st.style}.`, false); load(); }
}
function pickStyle(start) { if (preset && !presetDirty()) preset = null; stillAt = null; pick([]); secPick = null; disarm(); stylePick = start; render(); }
// The kicks (light) and claps (yellow) the automation plays now, as small marks under its blocks.
function hitMarks(box) {
  const w = axisW, c = document.createElement("canvas"); if (!w || !st.hits?.length || st.auto_mute) return;
  c.className = "tl-hits"; c.width = w * devicePixelRatio; c.height = 5 * devicePixelRatio;
  const g = c.getContext("2d"), px = c.width / (view.to - view.from);
  for (const [bar, kind] of st.hits) {
    if (bar < view.from || bar > view.to || kind === "hat" && px < 60) continue;
    g.fillStyle = kind === "clap" ? "#ffc64a" : kind === "hat" ? "#7d8a94" : "#d9fffa";
    g.fillRect(Math.round((bar - view.from) * px), kind === "hat" ? c.height * 0.5 : 0, Math.max(1, devicePixelRatio), c.height);
  }
  box.append(c);
}
function styleRow() {
  const r = row("tl-lane tl-styles" + (st.auto_mute ? " muted" : ""), "<span>Styl automatu</span>");
  msButtons(r.h, [["+", "", false, "Dodaj klocek stylu w wybranej sekcji", () => {
    // The part you picked; otherwise the one you are at or the first one still without a style block.
    const free = s => s && st.style_blocks.every(b => b.end_bar <= s.start_bar || b.start_bar >= s.end_bar);
    const sec = st.sections.find(s => s.start_bar === secPick) || [sectionAt(hereNow() ? live.bar : stillBar()), ...st.sections].find(free);
    if (!sec) return flash("Każda sekcja ma już klocek stylu. Kliknij klocek, żeby go zmienić, albo wybierz sekcję.", false);
    const style = st.styles.find(s => s === "spokojny" && s !== st.style) || st.styles.find(s => s !== st.style) || st.style;
    putStyle({ style, start: sec.start_bar, end: sec.end_bar });
  }]]);
  for (const g of styleGaps(st.style_blocks, st.bars)) {
    const el = document.createElement("div"); el.className = "sty-base"; el.style.left = pct(g.start); el.style.width = wid(g.start, g.end);
    el.innerHTML = `<span>${esc(st.style || "")}${st.style_blocks.length ? "" : ", cały utwór. Przeciągnij tu inny styl z paska wyżej, żeby zmienić tylko fragment"}</span>`;
    r.b.append(el);
  }
  const px = axisW / (view.to - view.from);
  for (const b of st.style_blocks) {
    const el = document.createElement("div");
    el.className = "tl-item sty" + ((b.end_bar - b.start_bar) * px < 34 ? " narrow" : "") + (stylePick === b.start_bar ? " sel" : "");
    el.style.left = pct(b.start_bar); el.style.width = wid(b.start_bar, b.end_bar); el.style.setProperty("--sty", styleColor(b.style));
    el.dataset.style = b.style; el.title = `Styl ${b.style}, ${barsText(b.start_bar, b.end_bar)}. Pociągnij krawędź, żeby zmienić długość. Delete usuwa.`;
    el.innerHTML = `<span>${esc(b.style)}</span>`;
    el.onmousedown = e => dragStyle(e, b, el);
    el.onmousemove = e => itemCursor(e, el);
    r.b.append(el);
  }
}
// Follows the mouse until it is released: Esc gives up. `step(ev)` draws, `done(ev, cancelled)` ends.
function followMouse(step, done) {
  const end = (ev, cancelled) => {
    removeEventListener("mousemove", step); removeEventListener("mouseup", up); removeEventListener("keydown", key, true);
    done(ev, cancelled);
  };
  const up = ev => { if (ev.button === 0) end(ev, false); };
  const key = ev => { if (ev.key === "Escape") { ev.stopPropagation(); end(ev, true); } };
  addEventListener("mousemove", step); addEventListener("mouseup", up); addEventListener("keydown", key, true);
}
function dragStyle(e, b, el) {
  if (e.button !== 0) return;
  if (tool === "cut") return flash("Nożyczki tną klocki świateł. Klocek stylu skróć, ciągnąc jego krawędź.", false);
  e.preventDefault(); flushNudge();
  const box = el.parentElement.getBoundingClientRect(), r = el.getBoundingClientRect(), x0 = e.clientX, tip = $("tltip");
  const mode = edgeAt(e.clientX, r.left, r.width), was = { start: b.start_bar, end: b.end_bar }, targets = styleTargets(b);
  let next = was;
  dragging = true;
  followMouse(ev => {
    if (Math.abs(ev.clientX - x0) < 4 && next === was) return;
    const perPx = (view.to - view.from) / box.width;
    next = dragStyleBlock(was, mode, (ev.clientX - x0) * perPx, st.bars, targets, SNAP_PX * perPx);
    el.style.left = pct(next.start); el.style.width = wid(next.start, next.end);
    const edge = mode === "end" ? next.end : next.start;
    snapLine(targets.includes(edge) ? edge : null);
    tip.textContent = `${b.style}: ${barsText(next.start, next.end)}`; tip.style.left = pct(edge); tip.hidden = false;
  }, (ev, cancelled) => {
    dragging = false; tip.hidden = true; snapLine(null);
    if (!cancelled && (next.start !== was.start || next.end !== was.end)) putStyle({ was: was.start, style: b.style, start: next.start, end: next.end });
    else pickStyle(was.start);
  });
}
// A style taken from the strip: over the timeline the part under the mouse lights up, and there the block lands.
function dragStyleIn(e, style) {
  if (e.button !== 0 || !st) return;
  dragStyleIn.dropped = false;
  const x0 = e.clientX, y0 = e.clientY;
  let chip = null, sec = null, draft = null;
  followMouse(ev => {
    if (!chip) {
      if (Math.hypot(ev.clientX - x0, ev.clientY - y0) < 6) return;
      dragging = true; getSelection()?.removeAllRanges();
      chip = document.createElement("div"); chip.className = "stychip"; chip.textContent = style; chip.style.setProperty("--sty", styleColor(style)); document.body.append(chip);
      draft = document.createElement("div"); draft.className = "tl-item sty draft"; draft.style.setProperty("--sty", styleColor(style)); draft.innerHTML = `<span>${esc(style)}</span>`;
    }
    ev.preventDefault();
    chip.style.left = ev.clientX + "px"; chip.style.top = ev.clientY + "px";
    const body = document.querySelector(".tl-styles .tl-body"), box = body.getBoundingClientRect(), all = $("tl").getBoundingClientRect();
    const over = ev.clientX >= box.left && ev.clientX <= box.right && ev.clientY >= all.top - 8 && ev.clientY <= all.bottom;
    sec = over ? sectionAt(Math.min(st.bars + 0.99, fracToBar(view, (ev.clientX - box.left) / box.width))) : null;
    if (sec) { draft.style.left = pct(sec.start_bar); draft.style.width = wid(sec.start_bar, sec.end_bar); if (!draft.isConnected) body.append(draft); }
    else draft.remove();
  }, async (ev, cancelled) => {
    if (!chip) return;
    chip.remove(); draft.remove(); dragging = false;
    dragStyleIn.dropped = ev.target?.closest?.("#style") != null;          // released on the strip: the click that follows is no choice
    if (cancelled || !sec) return;
    if (await putStyle({ style, start: sec.start_bar, end: sec.end_bar })) flash(`„${style}” na sekcji ${KIND[sec.kind] || sec.kind}. Pociągnij krawędź klocka, żeby go wydłużyć.`, false);
  });
}
// A field with a time that lands on a whole bar (the parts and the style blocks start on bars): left as it was, it keeps
// its bar; the arrows up and down move it by one bar.
function typedBar(id, was, last = st.bars) {
  const el = typeof id === "string" ? $(id) : id;
  if (el.value.trim() === at0(was)) return was;
  const sec = parseTime(el.value); return sec === null ? null : barNear(st, sec, last);
}
function timeArrows(el, was, last = st.bars) {
  el.onkeydown = e => {
    if (e.key === "Enter") return el.blur();
    if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
    e.preventDefault();
    el.value = at0(Math.max(1, Math.min(last, (typedBar(el, was, last) ?? was) + (e.key === "ArrowUp" ? 1 : -1))));
  };
}
function panelStyle(insp) {
  const b = styleBlock(), send = more => putStyle({ was: b.start_bar, style: b.style, start: b.start_bar, end: b.end_bar, ...more });
  insp.innerHTML = `
    <h2><i class="dot-rec" style="background:${styleColor(b.style)};box-shadow:none" aria-hidden="true"></i>Styl: ${esc(b.style)}</h2>
    <p class="lead">Na tym odcinku automat gra w tym stylu. Poza klockami gra styl całego utworu: <b>${esc(st.style || "–")}</b>. Twoje nagrania są zawsze na wierzchu.</p>
    <div class="card"><h3>Który styl</h3><div class="stylist" role="group" aria-label="Styl klocka">${st.styles.map(s =>
      `<button class="btn" data-to="${esc(s)}" aria-pressed="${s === b.style}" style="--sty:${styleColor(s)}"><i class="stydot" aria-hidden="true"></i>${esc(s)}</button>`).join("")}</div></div>
    ${changedPresets([b.style])}
    <div class="card"><h3>Odcinek</h3>
      <div class="styrange"><label for="syfrom">Od</label><input class="field" id="syfrom" value="${at0(b.start_bar)}" inputmode="decimal" autocomplete="off">
        <label for="syto">do</label><input class="field" id="syto" value="${at0(b.end_bar)}" inputmode="decimal" autocomplete="off"></div>
      <div class="secacts"><button class="btn" id="syhead" ${b.start_bar === 1 ? "disabled" : ""}>Od początku utworu</button>
        <button class="btn" id="sytail" ${b.end_bar === st.bars + 1 ? "disabled" : ""}>Do końca utworu</button></div>
      <p>Wydłużony klocek przykrywa sąsiednie klocki stylu.</p></div>
    <div class="insp-foot"><button class="btn" id="sydel">Usuń klocek</button>${st.presets.includes(b.style) ? `<button class="btn" id="syedit">Zmień ten preset</button>` : ""}<button class="btn" id="syclose">Zamknij</button></div>`;
  for (const x of insp.querySelectorAll("[data-to]")) x.onclick = () => { if (x.dataset.to !== b.style) send({ style: x.dataset.to }); };
  const range = () => {
    const from = typedBar("syfrom", b.start_bar), to = typedBar("syto", b.end_bar, st.bars + 1);
    if (!(from && to > from)) { flash(from && to ? "Koniec musi być po początku." : "Wpisz czas, np. 1:25."); return renderPanel(true); }
    if (from !== b.start_bar || to !== b.end_bar) send({ start: from, end: to });
  };
  $("syfrom").onchange = range; $("syto").onchange = range;
  timeArrows($("syfrom"), b.start_bar); timeArrows($("syto"), b.end_bar, st.bars + 1);
  $("syhead").onclick = () => send({ start: 1 });
  $("sytail").onclick = () => send({ end: st.bars + 1 });
  $("sydel").onclick = deleteStyle;
  if ($("syedit")) $("syedit").onclick = () => openPresets(b.style);
  wireChanged(insp);
  $("syclose").onclick = () => { stylePick = null; render(); };
}

// ---------------------------------------------------------------- your presets
// A preset is a style of your own: a base style and what is different in it. Saving one changes no finished show;
// a show made with an older version says so and offers to be worked out again.
let preset = null;                                // the one being edited: {was, name, spec, before, info}
let presetInfo = null;                            // /editor/presets
const presetDirty = () => !!preset && JSON.stringify([preset.name.trim(), preset.spec]) !== preset.before;
const BLINK_PL = { any: "jak w stylu", rare: "rzadko", medium: "średnio", often: "często" };
const MOTION_PL = { stop: "stoją", circle: "koło", eight: "ósemka", pan: "na boki", tilt: "góra–dół", wave: "fala", stagger_sweep: "przelot parami" };
const CYCLE_PL = { 4: "wolno", 2: "średnio", 1: "szybko" };
const POSITION_PL = { center: "środek parkietu", dj: "na DJ-a", crossed: "na krzyż", up: "w górę", down: "w dół", fan: "wachlarz", decenter: "na zewnątrz", left: "w lewo", right: "w prawo",
  cross_fan: "krzyżowe wiązki", pillar_pairs: "pionowe słupy" };
function changedPresets(names) {
  const list = st.presets_changed.filter(n => names.includes(n));
  return list.map(n => `<div class="card"><h3>„${esc(n)}” zmienił się później</h3>
    <p>Ten pokaz gra wersją presetu, z którą powstał.</p><button class="btn redo" data-redo="${esc(n)}">Przelicz ten utwór</button></div>`).join("");
}
function wireChanged(insp) {
  for (const b of insp.querySelectorAll("[data-redo]")) b.onclick = async () => {
    if (await post("/editor/preset/use", { name: b.dataset.redo })) { flash(`Utwór przeliczony z nowym „${b.dataset.redo}”. Ctrl+Z cofa.`, false); await load(); renderPanel(true); }
  };
}
function editPreset(p, copy = false) {
  const spec = JSON.parse(JSON.stringify(p ? p.spec : presetInfo.plain));
  if (!p && !presetInfo.bases.includes(spec.base)) spec.base = presetInfo.bases[0];
  preset = { was: p && !copy ? p.name : null, name: p ? (copy ? (p.name + " 2").slice(0, 24) : p.name) : "", spec, info: copy ? null : p };
  preset.before = p && !copy ? JSON.stringify([preset.name, preset.spec]) : "";
}
async function openPresets(name = null) {
  if (presetDirty()) { flash("Najpierw zapisz albo porzuć zmiany w presecie."); return; }
  presetInfo = await fetch("/editor/presets").then(r => r.ok ? r.json() : null).catch(() => null);
  if (!presetInfo) return flash("Nie udało się wczytać presetów.");
  editPreset(presetInfo.presets.find(p => p.name === (name || styleBlock()?.style || st.style)) || presetInfo.presets[0]);
  pick([]); secPick = null; disarm();
  render(); renderPanel(true);
}
async function savePreset(use) {
  const name = preset.name.trim().replace(/\s+/g, " ");
  if (!name) { flash("Nazwij preset, np. „delikatny wjazd”."); $("prname").focus(); return; }
  const was = preset.was, ok = await post("/editor/preset/save", { name, was, spec: preset.spec, use });
  presetInfo = await fetch("/editor/presets").then(r => r.ok ? r.json() : presetInfo).catch(() => presetInfo);
  const now = presetInfo.presets.find(p => p.name === name);
  if (now && (ok || JSON.stringify(now.spec) === JSON.stringify(preset.spec))) editPreset(now);
  if (ok) flash(use ? `„${name}” zapisany, ten utwór przeliczony. Ctrl+Z cofa zmianę w utworze.` : `„${name}” zapisany. Przeciągnij go na oś. Gotowe pokazy zostały, jak były.`, false);
  await load(); renderPanel(true);
}
function panelPreset(insp) {
  const s = preset.spec, info = preset.info, uses = preset.was && (st.style === preset.was || st.style_blocks.some(b => b.style === preset.was));
  const seg = (key, options, label) => `<div class="seg" role="group" aria-label="${label}">${options.map(([v, text]) =>
    `<button data-set="${key}" data-v="${esc(String(v))}" aria-pressed="${s[key] === v}">${esc(text)}</button>`).join("")}</div>`;
  const choose = (id, key, options) => `<select class="field" id="${id}"><option value="">jak w stylu</option>${options.map(([v, text]) =>
    `<option value="${v}" ${s[key] === v ? "selected" : ""}>${text}</option>`).join("")}</select>`;
  insp.innerHTML = `
    <div class="insp-top"><h2>Presety</h2><button class="btn" id="prnew">Nowy preset</button></div>
    <div class="stylist prlist" role="group" aria-label="Który preset zmieniasz">${presetInfo.presets.map(p =>
      `<button class="btn" data-preset="${esc(p.name)}" aria-pressed="${p.name === preset.was}" style="--sty:${styleColor(p.name)}"><i class="stydot" aria-hidden="true"></i>${esc(p.name)}</button>`).join("")}</div>
    <div class="prform">
      <label for="prname">Nazwa</label><input class="field" id="prname" maxlength="24" value="${esc(preset.name)}" placeholder="np. delikatny wjazd" autocomplete="off" spellcheck="false">
      <span>Na bazie</span>${seg("base", presetInfo.bases.map(b => [b, b]), "Styl bazowy")}
      <label for="prlevel">Jasność</label><div class="gain"><input type="range" id="prlevel" min="20" max="100" step="5" value="${Math.round(s.level * 100)}"><b class="num" id="prlevelv">${Math.round(s.level * 100)}%</b></div>
      <span>Miganie</span>${seg("blink", presetInfo.blink.map(b => [b, BLINK_PL[b]]), "Miganie")}
      <span>Kolory</span><div class="prcolors">${(s.colors || []).map((c, i) => `<span class="prcolor"><input type="color" data-color="${i}" value="${c}" aria-label="Kolor ${i + 1}"><button data-uncolor="${i}" aria-label="Usuń kolor ${i + 1}">×</button></span>`).join("")}
        ${(s.colors || []).length < 4 ? `<button class="btn" id="praddcolor">${s.colors ? "Dodaj" : "Wybierz własne"}</button>` : ""}${s.colors ? "" : `<span class="hint">jak w stylu</span>`}</div>
      <label for="prmotion">Ruch głów</label><div class="prheads">${choose("prmotion", "motion", presetInfo.motions.map(m => [m, MOTION_PL[m] || m]))}
        <label for="prcycle">Tempo</label>${choose("prcycle", "cycle", presetInfo.cycles.map(c => [c, CYCLE_PL[c]]))}
        <label for="prposition">Celują</label>${choose("prposition", "position", presetInfo.positions.map(p => [p, POSITION_PL[p] || p]))}</div>
      <span>Na dropie</span><div class="prchecks"><label><input type="checkbox" id="prstrobe" ${s.strobe ? "checked" : ""}> Stroboskop przed dropem, najwyżej 2 s</label>
        <label><input type="checkbox" id="prhit" ${s.hit ? "checked" : ""}> Biały błysk na wejściu</label></div>
      ${s.base !== "mój" ? "" : `<span>Wzory z</span><details class="prsongs" ${preset.songsOpen ? "open" : ""}><summary>${s.sources ? `${s.sources.length} z ${presetInfo.songs.length} utworów` : `wszystkich ${presetInfo.songs.length} utworów`}</summary>
        ${presetInfo.songs.map(([id, title]) => `<label><input type="checkbox" data-song="${esc(id)}" ${!s.sources || s.sources.includes(id) ? "checked" : ""}> ${esc(title)}</label>`).join("")}</details>`}
    </div>
    <div class="insp-foot prfoot"><button class="btn ${presetDirty() ? "btn-ok" : ""}" id="prsave" ${presetDirty() ? "" : "disabled"}>Zapisz</button>
      ${uses ? `<button class="btn" id="pruse" ${presetDirty() ? "" : "disabled"}>Zapisz i przelicz ten utwór</button>` : ""}
      ${preset.was ? `<button class="btn" id="prcopy" ${presetDirty() ? "disabled" : ""}>Zrób kopię</button>` : ""}
      ${info && (!info.built_in || info.changed) ? `<button class="btn" id="prdel">${info.built_in ? "Przywróć pierwotny" : "Usuń"}</button>` : ""}
      <button class="btn" id="prclose">${presetDirty() ? "Porzuć zmiany" : "Zamknij"}</button></div>`;
  const again = () => renderPanel(true), clean = fn => () => { if (presetDirty()) return flash("Najpierw zapisz albo porzuć zmiany w presecie."); fn(); again(); };
  for (const b of insp.querySelectorAll("[data-preset]")) b.onclick = clean(() => editPreset(presetInfo.presets.find(p => p.name === b.dataset.preset)));
  for (const b of insp.querySelectorAll("[data-set]")) b.onclick = () => { s[b.dataset.set] = b.dataset.v; if (b.dataset.set === "base" && s.base !== "mój") s.sources = null; again(); };
  $("prnew").onclick = clean(() => { editPreset(null); setTimeout(() => $("prname")?.focus()); });
  // Typing and sliding never rebuild the form under your hands; only its buttons learn that something changed.
  const touched = () => {
    const d = presetDirty(); $("prsave").disabled = !d; $("prsave").classList.toggle("btn-ok", d);
    if ($("pruse")) $("pruse").disabled = !d; if ($("prcopy")) $("prcopy").disabled = d; $("prclose").textContent = d ? "Porzuć zmiany" : "Zamknij";
  };
  $("prname").oninput = e => { preset.name = e.target.value; touched(); };
  $("prlevel").oninput = e => { s.level = +e.target.value / 100; $("prlevelv").textContent = e.target.value + "%"; touched(); };
  for (const c of insp.querySelectorAll("[data-color]")) c.oninput = () => { s.colors[+c.dataset.color] = c.value; touched(); };
  for (const c of insp.querySelectorAll("[data-uncolor]")) c.onclick = () => { s.colors.splice(+c.dataset.uncolor, 1); if (!s.colors.length) s.colors = null; again(); };
  if ($("praddcolor")) $("praddcolor").onclick = () => { s.colors = [...(s.colors || []), ["#ff2050", "#2060ff", "#20ffb0", "#ffb020"][(s.colors || []).length]]; again(); };
  $("prmotion").onchange = e => { s.motion = e.target.value || null; touched(); };
  $("prcycle").onchange = e => { s.cycle = e.target.value ? +e.target.value : null; touched(); };
  $("prposition").onchange = e => { s.position = e.target.value || null; touched(); };
  $("prstrobe").onchange = e => { s.strobe = e.target.checked; touched(); };
  $("prhit").onchange = e => { s.hit = e.target.checked; touched(); };
  const songs = [...insp.querySelectorAll("[data-song]")];
  if (songs.length) insp.querySelector(".prsongs").ontoggle = e => { preset.songsOpen = e.target.open; };
  for (const x of songs) x.onchange = () => {
    const on = songs.filter(b => b.checked).map(b => b.dataset.song);
    if (!on.length) { x.checked = true; return flash("Zostaw co najmniej jeden utwór."); }
    s.sources = on.length === songs.length ? null : on;
    insp.querySelector(".prsongs summary").textContent = s.sources ? `${on.length} z ${songs.length} utworów` : `wszystkich ${songs.length} utworów`; touched();
  };
  $("prsave").onclick = () => savePreset(false);
  if ($("pruse")) $("pruse").onclick = () => savePreset(true);
  if ($("prcopy")) $("prcopy").onclick = () => { editPreset(info, true); again(); $("prname").select(); };
  if ($("prdel")) $("prdel").onclick = async () => {
    if (!await post("/editor/preset/delete", { name: preset.was })) return;
    flash(info.built_in ? `„${preset.was}” jest znowu taki, jak na początku.` : `„${preset.was}” usunięty. Pokazy, które go mają, grają dalej.`, false);
    const name = info.built_in ? preset.was : null; preset = null; await load(); openPresets(name);
  };
  $("prclose").onclick = () => {
    if (presetDirty() && preset.info) editPreset(preset.info); else preset = null;
    render(); renderPanel(true);
  };
}
$("presets").onclick = () => { if (preset && !presetDirty()) { preset = null; render(); } else openPresets(); };

// "Jasność" is drawn with the mouse, not recorded: drag over an empty place, or + for a block where you are.
function fadeLane(lane) {
  const r = row("tl-lane lc-fade" + (silenced(lane) ? " muted" : ""), `<span>Jasność</span>`);
  const set = body => async () => { if (await post("/editor/lanes", { lanes: { [lane.name]: body } })) load(); };
  msButtons(r.h, [
    ["+", "add", false, "Dodaj klocek jasności: w wybranej sekcji albo tu, gdzie jesteś", () => addBlock(makeFade)],
    ["Wycisz", "", lane.mute, lane.mute ? "Ścieżka Jasność jest wyciszona. Kliknij, żeby grała" : "Wycisz ścieżkę Jasność", set({ mute: !lane.mute })],
    ["Solo", "", lane.solo, "Graj tylko ścieżkę Jasność", set({ solo: !lane.solo })],
  ]);
  const mine = st.items.filter(i => i.lane === lane.name);
  r.r.classList.toggle("empty", !mine.length);           // the slopes need height, an empty lane does not
  ghost(r.b);
  laneItems(r.b, mine, "fade");
  // Blocks of different lamps at the same time do not cover each other: each gets its own strip (heads, PARs, COB).
  const order = Object.keys(FADE_PL), apart = (a, b) => a.start < b.end && b.start < a.end && !a.groups.some(g => b.groups.includes(g));
  for (const it of mine) {
    if (!mine.some(o => apart(it, o))) continue;
    const at = it.groups.map(g => order.indexOf(g)), top = Math.min(...at), n = Math.max(...at) - top + 1;
    const el = r.b.querySelector(`.tl-item[data-id="${it.id}"]`);
    if (!el || n > at.length) continue;                // heads and COB together: no strip of their own
    el.classList.add("thin");
    el.style.top = `calc(.2rem + (100% - .4rem) * ${top / 4})`; el.style.bottom = `calc(.2rem + (100% - .4rem) * ${(4 - top - n) / 4} + 1px)`;
    const text = el.querySelector("span"); if (text) text.textContent = it.groups.map(g => FADE_PL[g]).join(", ");
  }
  if (!mine.length) r.b.insertAdjacentHTML("beforeend", `<span class="tl-empty">Pusto. Przeciągnij tu myszą albo kliknij +</span>`);
  r.b.onmousedown = e => { if (e.target === r.b) drawBlock(e, r.b, makeFade); };
}
// What the automation gives a lane of yours: faint under your blocks.
const AUTO_BELOW = { laser: "lasers", uv: "fx" };
function autoBelow(box, group) {
  if (st.auto_mute) return;
  const seen = st.items.filter(i => i.layer === "auto" && AUTO_BELOW[i.effect] === group && i.end > view.from && i.start < view.to);
  const meets = (i, o) => o !== i && o.start < i.end && i.start < o.end;      // two at once (both lasers): one name for both
  for (const [k, i] of seen.entries()) {
    const el = document.createElement("div"); el.className = "home-auto"; el.style.left = pct(i.start); el.style.width = wid(i.start, i.end);
    el.title = `Automat: ${i.label}${i.look ? `, ${i.look}` : ""}`;
    if ((i.end - i.start) * axisW / (view.to - view.from) > 60 && !seen.slice(0, k).some(o => meets(i, o)))
      el.innerHTML = `<span>${esc([i, ...seen.slice(k + 1).filter(o => meets(i, o))].map(o => o.label).filter((l, n, all) => all.indexOf(l) === n).join(" i "))}</span>`;
    box.append(el);
  }
}
// UV over a part or 4 bars, smoke just before the next drop (or where you are): both can be moved and stretched.
async function addFx(effect) {
  const at = hereNow() ? live.bar : stillBar(), spb = 240 / st.bpm, drop = st.sections.find(s => s.kind === "drop" && s.start_bar > at);
  let start = Math.max(1, Math.floor(at)), end = Math.min(st.bars + 1, start + 4);
  if (effect === "fog") {
    const len = Math.max(1, Math.round(3 / spb));
    if (drop) { end = drop.start_bar; start = Math.max(1, end - len); } else end = Math.min(st.bars + 1, start + len);
  }
  const r = await post("/editor/fx/add", { effect, start, end, level: 1 });
  if (r) { selected = r.id ?? null; await load(); flash(effect === "fog" ? (drop ? "Dym przed najbliższym dropem. Możesz go przesunąć." : "Dym dodany tu, gdzie jesteś.") : "UV dodane. Rozciągnij je myszą.", false); }
}
// "Dom": Hue, Govee and the strips. Faint underneath: what the automation gives them; your blocks lie over it.
function homeLane(lane) {
  const r = row("tl-lane lc-home" + (silenced(lane) ? " muted" : ""), `<span>Dom</span>`), auto = st.home_own && !st.auto_mute;
  const set = body => async () => { if (await post("/editor/lanes", { lanes: { [lane.name]: body } })) load(); };
  msButtons(r.h, [
    ["+", "add", false, "Dodaj klocek świateł domowych: w wybranej sekcji albo tu, gdzie jesteś", () => addBlock(makeHome)],
    ["Auto", "", st.home_own, st.home_own ? "Automat daje światłom domowym własne pomysły. Kliknij: niech tylko idą za lampami sceny"
                                       : "Światła domowe idą za lampami sceny. Kliknij: niech automat da im własne pomysły",
      async () => { if (await post("/editor/home/auto", { on: !st.home_own })) load(); }],
    ["Wycisz", "", lane.mute, lane.mute ? "Twoje klocki na ścieżce Dom są wyciszone. Kliknij, żeby grały" : "Wycisz twoje klocki na ścieżce Dom", set({ mute: !lane.mute })],
    ["Solo", "", lane.solo, "Graj tylko ścieżkę Dom", set({ solo: !lane.solo })],
  ]);
  const mine = st.items.filter(i => i.lane === lane.name), px = axisW / (view.to - view.from);
  ghost(r.b);
  for (const p of st.home_auto) {
    if (p.end <= view.from || p.start >= view.to) continue;
    const el = document.createElement("div"); el.className = "home-auto"; el.style.left = pct(p.start); el.style.width = wid(p.start, p.end);
    if ((p.end - p.start) * px > 40) el.innerHTML = `<span>${esc(p.label)}</span>`;
    nameInView(el, p.start, px);
    r.b.append(el);
  }
  laneItems(r.b, mine, "home");
  const places = sideBySide(mine), most = Math.max(1, ...[...places.values()].map(p => p.rows));
  r.r.style.setProperty("--rows", Math.min(3, most));
  for (const [id, { row: n, rows }] of places) {
    const el = r.b.querySelector(`.tl-item[data-id="${id}"]`); if (!el || rows < 2) continue;
    el.style.top = `calc(.2rem + (100% - .4rem) * ${n / rows})`; el.style.bottom = `calc(.2rem + (100% - .4rem) * ${(rows - n - 1) / rows} + 1px)`;
  }
  if (!mine.length && !st.home_auto.length) r.b.insertAdjacentHTML("beforeend", `<span class="tl-empty">${auto ? "Pusto." : "Idą za lampami sceny."} Przeciągnij tu myszą albo kliknij +</span>`);
  r.b.title = mine.length || !st.home_auto.length ? "" : "Blade napisy: co światłom domowym daje automat. Przeciągnij myszą, żeby położyć na tym własny klocek.";
  r.b.onmousedown = e => { if (e.target === r.b) drawBlock(e, r.b, makeHome); };
}
async function makeHome(start, end) {
  const made = await post("/editor/home/add", { start, end, look: homeLast.look, lamps: homeLast.lamps });
  if (made) { selected = made.id; stillAt = null; }
  load();
}
const homeLast = { look: "wave", lamps: Object.keys(HOME_PL) };    // a new block is like the last one you set
async function makeFade(start, end) {
  const made = await post("/editor/fade/add", { start, end, from: 1, to: 0 });
  if (made) { selected = made.id; stillAt = null; }
  load();
}
function addBlock(make) {
  const sec = st.sections.find(s => s.start_bar === secPick);
  if (sec) return make(sec.start_bar, Math.min(sec.end_bar, st.bars + 1));
  const at = Math.floor(hereNow() ? live.bar : stillBar()), start = Math.max(1, Math.min(at, st.bars + 1 - 4));
  make(start, Math.min(start + 4, st.bars + 1));
}
function drawBlock(e, body, make) {
  if (e.button !== 0) return;
  e.preventDefault();
  if (tool === "cut") return;
  const step = snapStep || 1e-9, from = barAtPointer(e, body, step), x0 = e.clientX, tip = $("tltip"), box = document.createElement("div");
  box.className = `tl-item it-rec draft${make === makeFade ? " fade" : ""}`;
  let span = null;
  dragging = true;
  const move = ev => {
    if (!span && Math.abs(ev.clientX - x0) < 4) return;          // a click is not a block
    span = drawnSpan(from, barAtPointer(ev, body, step), st.bars, Math.max(snapStep, 1 / 64));
    if (!box.parentElement) body.append(box);
    box.style.left = pct(span.start); box.style.width = wid(span.start, span.end);
    tip.textContent = `nowy klocek: ${at1(span.start)}–${at1(span.end)}`;
    tip.style.left = pct(span.end); tip.hidden = false;
  };
  const key = ev => { if (ev.key === "Escape") { ev.stopPropagation(); span = null; up(); } };
  const up = ev => {
    if (ev && ev.button !== 0) return;
    removeEventListener("mousemove", move); removeEventListener("mouseup", up); removeEventListener("keydown", key, true);
    tip.hidden = true; dragging = false; box.remove();
    if (span) make(span.start, span.end);
  };
  addEventListener("mousemove", move); addEventListener("mouseup", up); addEventListener("keydown", key, true);
}
// A diamond of a "Jasność" block, up and down; the stage (when it shows a still) stands where that diamond is.
function dragLevel(e, item, el, which) {
  if (e.button !== 0) return;
  e.preventDefault(); e.stopPropagation();
  flushNudge();
  if (selected !== item.id || picked.size) { pick([item.id]); markPicked(); renderPanel(true); }
  const box = el.getBoundingClientRect(), y0 = e.clientY, tip = $("tltip"), was = { from: item.from, to: item.to };
  let next = { ...was }, moved = false;
  dragging = true;
  const move = ev => {
    if (!moved && Math.abs(ev.clientY - y0) < 3) return;
    moved = true;
    next = { ...was, [which]: levelAt(ev.clientY - box.top, box.height, ev.shiftKey) };
    drawFade(el, next.from, next.to);
    tip.textContent = `${which === "from" ? "początek" : "koniec"}: ${Math.round(next[which] * 100)}%`;
    tip.style.left = pct(which === "from" ? item.start : item.end); tip.hidden = false;
  };
  const key = ev => { if (ev.key === "Escape") { ev.stopPropagation(); next = { ...was }; drawFade(el, was.from, was.to); up(); } };
  const up = async ev => {
    if (ev && ev.button !== 0) return;
    removeEventListener("mousemove", move); removeEventListener("mouseup", up); removeEventListener("keydown", key, true);
    tip.hidden = true; dragging = false;
    if (next[which] !== was[which]) setFade(item, { [which]: next[which] });
  };
  addEventListener("mousemove", move); addEventListener("mouseup", up); addEventListener("keydown", key, true);
}
function setFade(item, body) {
  if ("from" in body || "to" in body) stillAt = "to" in body && !("from" in body) ? Math.max(item.start, item.end - 1 / 16) : item.start;
  change("/editor/fade/set", { id: item.id, ...body });
}
function placePunch() {
  const band = $("punchband"); if (!band || !st) return;
  const on = rec.punch && rec.to > rec.from;
  band.hidden = !on;
  if (!on) return;
  const a = Math.max(1, rec.from, view.from), b = Math.min(st.bars + 1, rec.to, view.to);
  if (b <= a) { band.hidden = true; return; }      // outside the view
  band.style.left = pct(a); band.style.width = wid(a, b);
  band.innerHTML = `<span>nagra się tylko ${at0(rec.from)}–${at0(rec.to)}</span>`;
}
function placeHead() {
  const ph = $("playhead"); if (!ph || !st) return;
  const on = hereNow(), still = !on && stillMode();
  ph.hidden = !on && !still;
  ph.classList.toggle("still", still);
  if (!on && !still) return;
  const at = on ? Math.max(1, live.bar) : stillBar();              // before bar 1: at the start of the axis
  const inside = at >= view.from && at <= view.to;
  if (on && live.playing && zoomed() && !dragging && headInside && at > view.to) {   // played on past the view it was in:
    headInside = true;                                                                // the next page, like Premiere
    return setView(pan(view, at - view.from - (view.to - view.from) * 0.05, st.bars));
  }
  headInside = inside;   // scrolled away yourself: the view stays where you put it
  ph.classList.toggle("out", at < view.from || at > view.to);
  ph.style.left = pct(at);
  const text = on ? clock(live.t, true) : `podgląd ${at1(stillBar())}`;
  if (ph.firstChild.textContent !== text) ph.firstChild.textContent = text;
}

// ---------------------------------------------------------------- context panel
function renderPanel(force) {
  if (!st) return;
  for (const id of picked) if (!st.items.some(i => i.id === id)) picked.delete(id);
  if (selected === null || !picked.has(selected)) picked.clear();
  const kind = chosen().length > 1 ? "many" : selected !== null && st.items.some(i => i.id === selected) ? "item"
    : armed.size ? "rec" : preset ? "preset" : styleBlock() ? "style" : "sections";
  if (kind !== "style" && kind !== "preset") stylePick = null;
  if (kind !== "item" && kind !== "many" && selected !== null) selected = null;
  const insp = $("insp");
  if (!force && kind === panelKind) {
    if (kind === "preset") return;                   // your unsaved settings: only its own buttons redraw it
    if (insp.matches(":active")) return;             // a button is being pressed: redrawn now, it would lose the click
    // A block's panel keeps a time you are typing (the other field and the block follow the server);
    // other panels are not rebuilt under your hands while you are in one of their fields.
    if (kind === "item" && panelItem.refresh?.(st.items.find(i => i.id === selected))) return;
    if (kind !== "item" && insp.contains(document.activeElement) && document.activeElement !== document.body
        && ["INPUT", "SELECT"].includes(document.activeElement.tagName)) return;
  }
  const focused = insp.contains(document.activeElement) ? document.activeElement.id : "";
  const place = `${st.path}|${kind}|${selected}`, top = renderPanel.place === place ? insp.scrollTop : 0;    // the same block: where you had scrolled to
  renderPanel.place = place;
  panelKind = kind; panelItem.refresh = null;
  if (kind === "many") panelMany(insp);
  else if (kind === "rec") panelRec(insp);
  else if (kind === "item") panelItem(insp);
  else if (kind === "preset") panelPreset(insp);
  else if (kind === "style") panelStyle(insp);
  else panelSections(insp);
  insp.scrollTop = top;
  if (focused && $(focused) && !$(focused).disabled) $(focused).focus({ preventScroll: true });
}

function panelRec(insp) {
  const groups = st.lanes.filter(l => armed.has(l.name)).map(l => GROUP_PL[l.group]);
  const allGroups = new Set(recLanes().map(l => l.group)).size === new Set(st.lanes.filter(l => armed.has(l.name)).map(l => l.group)).size;
  const title = allGroups ? "Nagrywanie: wszystkie lampy" : "Nagrywanie: " + groups.join(" i ");
  const seg = (name, items, cur) => `<div class="seg" role="group" aria-label="${name}">${items.map(([v, l]) =>
    `<button data-v="${v}" aria-pressed="${v === cur}">${l}</button>`).join("")}</div>`;
  insp.innerHTML = `
    <h2 class="rech"><i class="dot-rec" aria-hidden="true"></i>${esc(title)}</h2>
    <div class="ctrls">
      <div class="ctrl"><small>Tryb</small>${seg("Tryb", [["overdub", "Dogrywanie"], ["replace", "Zastępowanie"]], rec.mode)}</div>
      <div class="ctrl"><small>Równaj do rytmu</small>${seg("Równaj do rytmu", QUANT.map(([v, l]) => [String(v), l]), String(rec.quant))}</div>
      <div class="ctrl"><label class="tog"><input type="checkbox" id="punch" ${rec.punch ? "checked" : ""}>Tylko fragment</label>
        <div class="punch"><input class="field" id="pfrom" value="${at0(rec.from)}" inputmode="decimal" autocomplete="off" aria-label="nagrywaj od" ${rec.punch ? "" : "disabled"}>–<input class="field" id="pto" value="${at0(Math.min(rec.to, st.bars + 1))}" inputmode="decimal" autocomplete="off" aria-label="nagrywaj do" ${rec.punch ? "" : "disabled"}>
        <small class="lbl" style="margin-left:.6rem">opóźnienie</small><input class="field" type="number" id="latency" step="10" value="${rec.latency}" aria-label="opóźnienie w milisekundach"><small class="lbl">ms</small></div></div>
    </div>
    <div class="kb" id="kb"></div>
    <div class="faders" id="faders"><div class="kb-label"><b>Jasność</b>${deskOn() ? "" : "<span>gdy gra Edycja</span>"}</div>${Object.entries(LAMPS_PL).map(([g, name]) =>
      `<label class="fader" id="fader-${g}"><span>${name}</span><input type="range" min="0" max="100" step="1" ${deskOn() ? "" : "disabled"} aria-label="Jasność: ${name}"><b></b></label>`).join("")}</div>
    <div class="insp-foot tight">
      <button class="btn btn-rec" id="stop">Zakończ nagrywanie</button>
      <button class="btn" id="undo" ${st.can_undo ? "" : "disabled"}>Cofnij</button>
      ${st.undo_take ? `<button class="btn" id="undotake">Cofnij całe nagranie</button>` : ""}
      <span class="hint">Kliknij pad albo naciśnij klawisz. Dolny rząd działa, póki trzymasz.</span>
    </div>`;
  const [mode, quant] = insp.querySelectorAll(".ctrls .seg");
  for (const b of mode.children) b.onclick = () => { rec.mode = b.dataset.v; renderPanel(true); };
  for (const b of quant.children) b.onclick = () => { rec.quant = +b.dataset.v; renderPanel(true); };
  $("punch").onchange = e => { rec.punch = e.target.checked; rec.section = false; $("pfrom").disabled = $("pto").disabled = !rec.punch; placePunch(); };
  const range = (el, field) => {
    const bar = typedBar(el, rec[field], st.bars + 1), next = { from: rec.from, to: rec.to, [field]: bar };
    if (field === "from" && bar !== null && next.to <= bar) next.to = Math.min(st.bars + 1, bar + 8);     // a later start takes the end with it
    if (bar === null) flash("Wpisz czas, np. 1:25.");
    else if (next.to <= next.from) flash("Koniec fragmentu musi być po początku.");
    else Object.assign(rec, next);
    $("pfrom").value = at0(rec.from); $("pto").value = at0(rec.to); placePunch();
  };
  $("pfrom").onchange = e => range(e.target, "from");
  $("pto").onchange = e => range(e.target, "to");
  timeArrows($("pfrom"), rec.from); timeArrows($("pto"), rec.to, st.bars + 1);
  $("latency").oninput = e => { rec.latency = +e.target.value || 0; };
  $("stop").onclick = () => { disarm(); render(); };
  if ($("undotake")) $("undotake").onclick = undoTake;
  $("undo").onclick = undo;
  for (const g of Object.keys(LAMPS_PL)) {
    const input = $("fader-" + g).querySelector("input");
    input.oninput = () => moveFader(g, input.value / 100);
    input.onpointerup = () => input.blur();            // the keys and Space go on working
  }
  renderKeyboard(); renderFaders();
}

// ---------------------------------------------------------------- brightness sliders
// A slider you move shows at once (over the show's own "Jasność"). With REC on and the music playing in Edycja its
// movement is recorded; when the music or REC stops it becomes blocks and the slider follows the show again.
const fader = { held: {}, curves: {}, seen: 0, from: {}, path: null };
// Recorded movements stay here until the program has them; not answered: sent again, as they were.
const tapes = outbox(async tape => {
  const { data, error, refused } = await ask("/editor/fade/record", tape);
  if (data) flash(data.count ? `Nagrany ruch suwaków: ${klocki(data.count)} na ścieżce Jasność.` : "Suwak na 100%: w tym miejscu nie ma już przyciemnienia.", false);
  else flash(refused ? `Nagranie suwaków nie weszło do pokazu: ${error}` : "Ruch suwaków jeszcze niezapisany. Zapiszę go, gdy program odpowie.");
  return refused ? "refused" : !!data;
});
async function sendTapes() {
  clearTimeout(sendTapes.t);
  const sent = await tapes.flush();
  if (sent === "refused") { await load(); savedAt = 0; $("saved").textContent = "Nagranie nie weszło"; }
  else if (sent) { markSaved(); await load(); }
  else { $("saved").textContent = "Niezapisane"; sendTapes.t = setTimeout(sendTapes, 2000); }
}
const fadersRec = () => armed.size > 0 && deskHere() && !player.paused && live.bar >= 1 && live.bar < st.bars + 1
  && (!rec.punch || (live.bar >= rec.from && live.bar < rec.to));
const auditions = inTurn();         // keys and sliders shown on the stage: in the order you moved them
const tryOut = body => auditions(() => fetch("/editor/audition", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: AbortSignal.timeout(4000) }).catch(() => null));
const sendFader = (group, level) => tryOut({ path: st.path, fade: group, level });
function moveFader(g, level) {
  if (!deskOn()) return;
  fader.held[g] = level;
  if (fader.timer) return;                             // at most 25 times a second, always the last place
  fader.timer = setTimeout(() => { fader.timer = null; if (st) for (const [k, v] of Object.entries(fader.held)) sendFader(k, v); }, 40);
}
function letFadersGo(groups = Object.keys(fader.held)) {
  for (const g of groups) { delete fader.held[g]; delete fader.curves[g]; if (st) sendFader(g, null); }    // what it did since the save is no recording
}
// Every frame: follow the held sliders, or show what the show itself does there.
function tickFaders() {
  if (!st) return;
  const bar = live.bar, going = fadersRec(), begun = Object.keys(fader.curves).length > 0;
  if (begun && (!going || fader.path !== st.path || bar < fader.seen - 0.02 || bar > fader.seen + 1)) saveFaders(!going);
  if (going) {
    for (const [g, level] of Object.entries(fader.held)) {
      const curve = fader.curves[g];
      if (!curve) { fader.curves[g] = [[bar, level]]; fader.path = st.path; continue; }
      const [at, was] = curve.at(-1);
      if (level === was) continue;
      if (fader.seen > at) curve.push([fader.seen, was]);          // it stood still until now
      curve.push([bar, level]);
    }
    fader.seen = bar;
  }
  renderFaders();
}
async function saveFaders(release = true) {
  const curves = fader.curves, path = fader.path, end = fader.seen, moves = {};
  fader.curves = {};
  for (const [g, points] of Object.entries(curves)) {
    if (end > points.at(-1)[0]) points.push([end, points.at(-1)[1]]);
    if (end - points[0][0] >= 1 / 16) moves[g] = { from: +points[0][0].toFixed(4), to: +end.toFixed(4), parts: faderParts(points) };
  }
  if (Object.keys(moves).length) tapes.add({ path, moves, take: takeId });
  if (tapes.size()) await sendTapes();
  if (release) letFadersGo();
}
function renderFaders() {
  if (!$("faders")) return;
  const bar = hereNow() ? live.bar : stillBar(), items = st.items.filter(i => i.effect === "fade" && !(laneOf(i.lane) && silenced(laneOf(i.lane))));
  for (const g of Object.keys(LAMPS_PL)) {
    const box = $("fader-" + g), input = box.querySelector("input"), mine = g in fader.held;
    const v = Math.round(100 * (mine ? fader.held[g] : faderAt(items, g, bar)));
    if (+input.value !== v && !input.matches(":active")) input.value = v;
    setNode(box.querySelector("b"), `${v}%`);
    box.classList.toggle("on", mine); box.classList.toggle("rec", g in fader.curves);
  }
}
const setNode = (el, text) => { if (el.textContent !== text) el.textContent = text; };
function renderKeyboard() {
  const kb = $("kb"); if (!kb) return;
  const armedGroups = new Set(st.lanes.filter(l => armed.has(l.name)).map(l => l.group));
  const parts = r => [r, ...(r.beside || [])];
  const look = p => `kb-${p.group}${armedGroups.has(p.group) ? "" : " dim"}`;
  kb.innerHTML = KB_ROWS.map(r => `<div class="kb-row" style="--offset:${r.offset}">
      <div class="kb-label">${parts(r).map(p => `<b class="${look(p)}">${GROUP_TITLE[p.group]}</b>`).join("")}</div>
      <div class="kb-keys">${parts(r).flatMap(p => [...p.keys].map(k => [p, k])).map(([p, k]) => { const a = st.keys[k]; if (!a) return "";
        const sw = a.swatch ? `<i class="kb-swatch">${a.swatch.map(c => `<s style="background:${esc(c)}"></s>`).join("")}</i>` : "";
        return `<button type="button" class="kb-key ${look(p)}${held.has(k) ? " on" : ""}" id="key-${k}" data-light-key="${k}" title="${esc(a.label)}${a.kind === "hold" ? " (trzymaj)" : ""}"><em>${k.toUpperCase()}</em><span>${esc(a.label)}</span>${sw}</button>`; }).join("")}</div>
    </div>`).join("");
}

// "Solo mój": in this block the automation leaves its lamps alone and the block gives their light.
function soloCard(it, g) {
  const lamps = g === "par_colors" ? "PAR-ów" : "głów", pct = Math.round((it.gain ?? 1) * 100), lit = it.solo || st.auto_mute;
  return `<div class="card solo-card">
      <h3>Solo: światło tylko z tego klocka</h3>
      <button class="btn solo-toggle" id="msolo" aria-pressed="${it.solo}">${it.solo ? "Solo włączone" : "Włącz solo"}</button>
      <p>${it.solo ? `W czasie tego bloku automat nie rusza ${lamps}: ani ruchu, ani koloru, ani jasności, ani swoich błysków. Światło daje ten blok.`
                   : `Automat dalej dokłada ${g === "par_colors" ? "PAR-om" : "głowom"} kolor, jasność i błyski. Włącz solo, żeby w tym klocku nie mieszał.`}</p>
      <label class="gain">Jasność bloku <input type="range" id="mgain" min="0" max="100" step="5" value="${pct}" ${lit ? "" : "disabled"}>
        <output id="mgainv">${pct}%</output></label>
      ${lit ? "" : `<p class="hint">Jasność działa w bloku solo i wtedy, gdy grają tylko twoje klocki.</p>`}
    </div>`;
}
// A "Jasność" block: brightness at its start and end, and on which lamps.
const FADE_PRESETS = [["Ściemnij", 1, 0], ["Rozjaśnij", 0, 1], ["Przygaś do 30%", 1, 0.3]];
function fadeCard(it) {
  const slider = (id, name, v) => `<label class="gain"><span>${name}</span><input type="range" id="${id}" min="0" max="100" step="5" value="${Math.round(v * 100)}">
      <output id="${id}v">${Math.round(v * 100)}%</output></label>`;
  return `<div class="card fade-card">
      <h3>Jasność</h3>
      <div class="fade-row">${FADE_PRESETS.map(([name, a, b], n) => `<button class="btn" id="fp${n}" aria-pressed="${it.from === a && it.to === b}">${name}</button>`).join("")}</div>
      ${slider("ffrom", "Początek", it.from)}${slider("fto", "Koniec", it.to)}
      <div class="fade-row" role="group" aria-label="Lampy"><span>Lampy</span>${Object.entries(FADE_PL).map(([k, name]) =>
        `<button class="btn" id="fl-${k}" aria-pressed="${it.groups.includes(k)}">${name}</button>`).join("")}</div>
      <p>Po klocku światło od razu wraca do normy. Twoje błyski i strobo (Z, X, C) zostają na pełnej mocy.</p>
    </div>`;
}
function wireFade(it) {
  let groups = it.groups;                            // two quick clicks count both, before the server answers
  FADE_PRESETS.forEach(([, from, to], n) => { $("fp" + n).onclick = () => setFade(it, { from, to }); });
  for (const [id, field] of [["ffrom", "from"], ["fto", "to"]]) {
    $(id).oninput = () => {
      $(id + "v").textContent = `${$(id).value}%`;
      const el = document.querySelector(".tl-item.fade.sel"); if (el) drawFade(el, $("ffrom").value / 100, $("fto").value / 100);
    };
    $(id).onchange = () => setFade(it, { [field]: +$(id).value / 100 });
  }
  for (const k of Object.keys(FADE_PL)) $("fl-" + k).onclick = () => {
    const next = groups.includes(k) ? groups.filter(g => g !== k) : [...groups, k];
    if (!next.length) return flash("Zostaw co najmniej jedne lampy.");
    groups = next; $("fl-" + k).setAttribute("aria-pressed", next.includes(k));
    setFade(it, { groups: next });
  };
}
// A block for the home lamps: what they do, which of them, in what colours.
function homeCard(it) {
  const pct = Math.round(it.level * 100);
  return `<div class="card fade-card home-card">
      <h3>Co robią</h3>
      <div class="fade-row" role="group" aria-label="Co robią">${Object.entries(st.home_looks).map(([k, name]) =>
        `<button class="btn" id="hl-${k}" aria-pressed="${it.look === k}">${name}</button>`).join("")}</div>
      <div class="fade-row" role="group" aria-label="Światła"><span>Światła</span>${Object.entries(HOME_PL).map(([k, name]) =>
        `<button class="btn" id="hg-${k}" aria-pressed="${it.groups.includes(k)}">${name}</button>`).join("")}</div>
      ${it.look === "color" || it.look === "dark" ? "" : tempoRow("Tempo", "ht", [null, ...st.home_tempos], it.tempo ?? null, "zwykłe")}
      ${it.look === "rainbow" || it.look === "dark" ? "" : `<div class="fade-row prcolors"><span>Kolory</span>${(it.colors || []).map((c, i) =>
        `<span class="prcolor"><input type="color" data-hc="${i}" value="${c}" aria-label="Kolor ${i + 1}"><button data-hx="${i}" aria-label="Usuń kolor ${i + 1}">×</button></span>`).join("")}
        ${it.colors ? "" : `<span class="hint">takie jak w pokazie</span>`}${(it.colors || []).length < 4 ? `<button class="btn" id="hcadd">${it.colors ? "Dodaj" : "Wybierz własne"}</button>` : ""}</div>`}
      ${it.look === "dark" ? "" : `<label class="gain"><span>Jasność</span><input type="range" id="hlevel" min="0" max="100" step="5" value="${pct}"><output id="hlevelv">${pct}%</output></label>`}
      ${it.groups.some(g => g === "strips" || g === "back") ? `<p>Listwy i lampa za monitorem przyjmują nowy kolor najwyżej co kilka sekund, więc szybkie tempo widać na Hue, Hexie i Glide.</p>` : ""}
    </div>`;
}
function wireHome(it) {
  let groups = it.groups;                            // two quick clicks count both, before the server answers
  const set = body => {
    if (body.look) homeLast.look = body.look;
    if (body.lamps) homeLast.lamps = body.lamps;
    stillAt = null; change("/editor/home/set", { id: it.id, ...body });
  };
  for (const k of Object.keys(st.home_looks)) $("hl-" + k).onclick = () => set({ look: k });
  for (const k of Object.keys(HOME_PL)) $("hg-" + k).onclick = () => {
    const next = groups.includes(k) ? groups.filter(g => g !== k) : [...groups, k];
    if (!next.length) return flash("Zostaw co najmniej jedne światła.");
    groups = next; $("hg-" + k).setAttribute("aria-pressed", next.includes(k)); set({ lamps: next });
  };
  for (const b of document.querySelectorAll("[data-ht]")) b.onclick = () => set({ tempo: b.dataset.ht ? +b.dataset.ht : null });
  const colors = [...(it.colors || [])];
  for (const c of document.querySelectorAll("[data-hc]")) c.onchange = () => { colors[+c.dataset.hc] = c.value; set({ colors }); };
  for (const c of document.querySelectorAll("[data-hx]")) c.onclick = () => { colors.splice(+c.dataset.hx, 1); set({ colors: colors.length ? colors : null }); };
  if ($("hcadd")) $("hcadd").onclick = () => set({ colors: [...colors, ["#ff2050", "#2060ff", "#20ffb0", "#ffb020"][colors.length]] });
  if ($("hlevel")) { $("hlevel").oninput = () => { $("hlevelv").textContent = `${$("hlevel").value}%`; }; $("hlevel").onchange = () => set({ level: +$("hlevel").value / 100 }); }
}
// Buttons for a tempo in bars: how often the thing happens.
const tempoRow = (name, attr, list, now, none) => `<div class="fade-row" role="group" aria-label="${name}"><span>${name}</span>${list.map(v =>
  `<button class="btn" data-${attr}="${v ?? ""}" aria-pressed="${v === now}">${v === null ? none : BARS_PL[v]}</button>`).join("")}<small class="hint">taktu</small></div>`;
const tune = (it, body) => { stillAt = null; change("/editor/item/tune", { id: it.id, ...body }); };
// What this kind of block does: a strobe or a flash, a laser, a movement, a colour.
function kindCard(it) {
  const pickers = (colors, max) => `<div class="fade-row prcolors"><span>Kolory</span>${colors.map((c, i) => `<span class="prcolor"><input type="color" data-kc="${i}" value="${c}" aria-label="Kolor ${i + 1}">${max > 1 ? `<button data-kx="${i}" aria-label="Usuń kolor ${i + 1}">×</button>` : ""}</span>`).join("")}${colors.length < max ? `<button class="btn" id="kcadd">Dodaj</button>` : ""}</div>`;
  const options = (values, chosen) => values.map(v => `<option value="${esc(v.id)}" ${v.id === chosen ? "selected" : ""}>${esc(v.name)}</option>`).join("");
  const gobo = st.gobos?.length ? `<label class="fade-row"><span>Gobo</span><select class="field" id="kgobo">${options(st.gobos.map(g =>
    g.physical === false ? { ...g, name: `${g.name} (podgląd 3D)` } : g), it.gobo || "open")}</select></label>` : "";
  if (it.on) return `<div class="card fade-card"><h3>${it.effect === "strobe" ? "Strobo" : "Błysk"}</h3>
      ${it.effect === "strobe" ? `<label class="fade-row"><span>Błyski</span><select class="field" id="ktiming">
        <option value="music" ${it.timing === "music" ? "selected" : ""} ${st.heard ? "" : "disabled"}>Do muzyki</option>
        <option value="hz" ${it.timing === "music" ? "" : "selected"}>Stałe Hz</option></select></label>
        ${it.timing === "music" ? "" : `<label class="gain"><span>Tempo</span><input type="range" id="khz" min="1" max="12" step="1" value="${it.hz}"><output id="khzv">${it.hz}/s</output></label>`}` : ""}
      <div class="fade-row" role="group" aria-label="Lampy"><span>Lampy</span>${Object.entries(LAMPS_PL).map(([k, name]) => `<button class="btn" data-kl="${k}" aria-pressed="${it.on.includes(k)}">${k === "heads" && it.one_head ? `Głowa ${it.one_head.split("_").at(-1)}` : name}</button>`).join("")}</div>
      ${pickers([it.color], 1)}</div>`;
  if (it.effect === "laser") return `<div class="card fade-card"><h3>Laser</h3>
      <div class="fade-row" role="group" aria-label="Laser"><span>Który</span>${rig.fixtures.filter(f => f.kind === "laser").map(f => [f.key, esc(f.name)]).map(([k, name]) => `<button class="btn" data-kz="${k}" aria-pressed="${it.laser === k}">${name}</button>`).join("")}</div>
      <label class="fade-row"><span>Wzór</span><select class="field" id="klook" ${st.laser_presets?.[it.laser]?.length ? "" : "disabled"}>
        <option value="">Domyślny</option>${options(st.laser_presets?.[it.laser] || [], it.look)}</select></label>
      <label class="fade-row"><input type="checkbox" id="klaseronly" ${it.laser_only ? "checked" : ""}> Tylko lasery</label>
      ${it.laser_only ? `<label class="fade-row"><span>Wygaszenie tła</span><select class="field" id="kdarklead">
        ${[0, 1, 2, 4].map(s => `<option value="${s}" ${s === it.dark_lead ? "selected" : ""}>${s ? `${s} s wcześniej` : "razem z wejściem"}</option>`).join("")}</select></label>` : ""}
      ${tempoRow("Miga co", "kb", [null, ...st.blinks], it.blink ?? null, "świeci ciągle")}
      ${it.blink && !st.blink_tried.includes(it.laser) ? `<p>Miganie widać na razie tylko w podglądzie. Prawdziwy laser świeci w tym klocku ciągle, dopóki nie sprawdzimy migania przy lampach.</p>` : ""}</div>`;
  if (it.move) {
    const choice = (field, names) => `<select class="field" data-km="${field}" aria-label="${field}">${st.moves[field].map(v => `<option value="${v}" ${v === it.move[field] ? "selected" : ""}>${names[v] ?? v}</option>`).join("")}</select>`;
    return `<div class="card fade-card movecard"><h3>Ruch głów</h3>
      <div class="fade-row"><span>Celują</span>${choice("position", POSITION_PL)}</div>
      <div class="fade-row"><span>Ruch</span>${choice("motion", MOTION_PL)}</div>
      ${it.move.motion === "stop" ? "" : `<div class="fade-row"><span>Raz na</span>${choice("cycle", Object.fromEntries(st.moves.cycle.map(c => [c, `${BARS_PL[c]} ${c > 1 ? "takty" : "taktu"}`])))}</div>
      <div class="fade-row"><span>Wielkość</span>${choice("size", { small: "mała", medium: "średnia", large: "duża" })}</div>
      <div class="fade-row"><span>Głowy</span>${choice("phase", { together: "razem", mirror: "w lustrze", alternate: "na zmianę", wave: "jedna po drugiej" })}</div>`}${gobo}</div>`;
  }
  if (["move", "circle", "spot"].includes(it.effect) && gobo) return `<div class="card fade-card"><h3>Głowy</h3>${gobo}</div>`;
  if (it.effect === "palette" && it.swatch) return `<div class="card fade-card"><h3>Kolory</h3>${pickers(it.swatch, 4)}</div>`;
  return "";
}
function wireKind(it) {
  if ($("khz")) { $("khz").oninput = () => { $("khzv").textContent = `${$("khz").value}/s`; }; $("khz").onchange = () => tune(it, { hz: +$("khz").value }); }
  if ($("ktiming")) $("ktiming").onchange = e => tune(it, { timing: e.target.value });
  if ($("klook")) $("klook").onchange = e => tune(it, { look: e.target.value || null });
  if ($("klaseronly")) $("klaseronly").onchange = e => tune(it, { laser_only: e.target.checked });
  if ($("kdarklead")) $("kdarklead").onchange = e => tune(it, { dark_lead: Number(e.target.value) });
  if ($("kgobo")) $("kgobo").onchange = e => tune(it, { gobo: e.target.value === "open" ? null : e.target.value });
  let on = it.on;                                    // two quick clicks count both
  for (const b of document.querySelectorAll("[data-kl]")) b.onclick = () => {
    const k = b.dataset.kl, next = on.includes(k) ? on.filter(g => g !== k) : [...on, k];
    if (!next.length) return flash("Zostaw co najmniej jedne lampy.");
    on = next; b.setAttribute("aria-pressed", next.includes(k)); tune(it, { lamps: next });
  };
  for (const b of document.querySelectorAll("[data-kz]")) b.onclick = () => tune(it, { laser: b.dataset.kz });
  for (const b of document.querySelectorAll("[data-kb]")) b.onclick = () => tune(it, { blink: b.dataset.kb ? +b.dataset.kb : null });
  for (const x of document.querySelectorAll("[data-km]")) x.onchange = () => { x.blur(); tune(it, { move: { [x.dataset.km]: x.dataset.km === "cycle" ? +x.value : x.value } }); };
  const colors = it.on ? [it.color] : [...(it.swatch || [])], send = () => tune(it, it.on ? { color: colors[0] } : { colors });
  for (const c of document.querySelectorAll("[data-kc]")) c.onchange = () => { colors[+c.dataset.kc] = c.value; send(); };
  for (const c of document.querySelectorAll("[data-kx]")) c.onclick = () => { if (colors.length < 2) return flash("Zostaw co najmniej jeden kolor."); colors.splice(+c.dataset.kx, 1); send(); };
  if ($("kcadd")) $("kcadd").onclick = () => { colors.push(["#ff2050", "#2060ff", "#20ffb0", "#ffb020"][colors.length]); send(); };
}
// How strong the block is from its start to its end: points on a line, the same for every kind of block.
const CURVES = [["Równo", [[0, 1], [1, 1]]], ["Narasta", [[0, 0.1], [1, 1]]], ["Opada", [[0, 1], [1, 0.1]]], ["Finał", [[0, 0.1], [0.75, 0.1], [1, 1]]],
  ["Uderzenie", [[0, 0.1], [0.75, 0.1], [0.75, 1], [1, 1]]], ["Fale", [[0, 0.2], [0.25, 1], [0.5, 0.2], [0.75, 1], [1, 0.2]]]];
const curveOf = it => it.curve || (it.effect === "fade" ? [[0, it.from], [1, it.to]] : [[0, 1], [1, 1]]);
function curveCard(it) {
  if (!it.curved) return "";
  return `<div class="card fade-card curve-card" id="curvecard"><h3>${it.effect === "fade" ? "Krzywa jasności" : "Siła w czasie klocka"}</h3>
      <div class="cvbox" id="cvbox"><svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><polygon/><polyline vector-effect="non-scaling-stroke"/></svg></div>
      <div class="cvaxis num"><span>${at1(it.start)}</span><output id="cvat"></output><span>${at1(it.end)}</span></div>
      <div class="fade-row">${CURVES.map(([name], n) => `<button class="btn" data-cv="${n}">${name}</button>`).join("")}</div>
      <p>Kliknij wykres, żeby dodać punkt, i ciągnij go. Prawy klawisz na punkcie go usuwa.</p></div>`;
}
function wireCurve(it) {
  const box = $("cvbox"); if (!box) return;
  let points = curveOf(it).map(p => [...p]);
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const send = () => tune(it, { curve: it.effect !== "fade" && same(points, CURVES[0][1]) ? null : points });
  const draw = () => {
    box.querySelector("polyline").setAttribute("points", curvePoly(points));
    box.querySelector("polygon").setAttribute("points", `0,100 ${curvePoly(points)} 100,100`);
    for (const el of box.querySelectorAll(".cvp")) el.remove();
    points.forEach(([x, y], i) => {
      const p = document.createElement("i"); p.className = "cvp"; p.dataset.i = i; p.style.left = `${x * 100}%`; p.style.top = `${100 - y * 100}%`; box.append(p);
    });
    for (const b of document.querySelectorAll("[data-cv]")) b.setAttribute("aria-pressed", same(points, CURVES[+b.dataset.cv][1]));
  };
  const place = ev => { const r = box.getBoundingClientRect(); return [(ev.clientX - r.left) / r.width, 1 - (ev.clientY - r.top) / r.height]; };
  const beats = (it.end - it.start) * 4;             // the points catch the beats; with Shift they stand anywhere
  const toBeat = (x, ev) => { if (ev.shiftKey) return x; const at = Math.round((it.start + x * (it.end - it.start) - 1) * 4) / 4 + 1; const b = (at - it.start) / (it.end - it.start); return Math.abs(b - x) < Math.min(0.02, 0.4 / beats) ? b : x; };
  box.onpointerdown = e => {
    if (e.button !== 0) return;
    e.preventDefault(); box.setPointerCapture(e.pointerId);
    const was = points.map(p => [...p]);
    let i = e.target.dataset.i;
    if (i === undefined) {
      if (points.length >= 32) return flash("Krzywa ma już 32 punkty.");
      const [x, y] = place(e); ({ points, i } = curveAdd(points, toBeat(x, e), y));
    }
    i = +i; dragging = true; draw();
    const say = () => { $("cvat").textContent = `${at1(it.start + points[i][0] * (it.end - it.start))}: ${Math.round(points[i][1] * 100)}%`; };
    say();
    box.onpointermove = ev => { const [x, y] = place(ev); points = curveMove(points, i, toBeat(x, ev), y); draw(); say(); };
    box.onpointerup = box.onpointercancel = () => {
      box.onpointermove = box.onpointerup = box.onpointercancel = null; dragging = false;
      if (!same(points, was)) send();
    };
  };
  box.oncontextmenu = e => {
    e.preventDefault();
    const i = e.target.dataset.i, next = i === undefined ? points : curveDrop(points, +i);
    if (next.length !== points.length) { points = next; draw(); send(); }
  };
  for (const b of document.querySelectorAll("[data-cv]")) b.onclick = () => { points = CURVES[+b.dataset.cv][1].map(p => [...p]); draw(); send(); };
  draw();
}
// The lane's own name ("Rec 2") says nothing, unless two lanes hold the same kind of blocks.
const laneTwin = l => !!GROUP_TITLE[l.group] && l.name !== GROUP_TITLE[l.group] && st.lanes.some(o => o !== l && o.group === l.group);
const laneTitle = l => (GROUP_TITLE[l.group] || esc(l.name)) + (laneTwin(l) ? `, ${esc(l.name)}` : "");
// Several blocks: what they are, and what can be done with all of them.
function panelMany(insp) {
  const items = st.items.filter(i => picked.has(i.id));
  const from = Math.min(...items.map(i => i.start)), to = Math.max(...items.map(i => i.end));
  const lanes = st.lanes.map(l => [l, items.filter(i => i.lane === l.name).length]).filter(([, n]) => n);
  insp.innerHTML = `
    <h2>Zaznaczone: ${klocki(items.length)}</h2>
    <dl class="facts">
      <dt>Ścieżki</dt><dd>${lanes.map(([l, n]) => `${GROUP_TITLE[l.group] || esc(l.name)} (${n})`).join(", ")}</dd>
      <dt>Miejsce</dt><dd class="num">${at1(from)}–${at1(to)}</dd>
    </dl>
    <p class="lead">Przeciągnij jeden z nich, a przesuną się wszystkie. Strzałki ← → też przesuwają całość.
      Ctrl+klik dokłada klocek albo go zdejmuje.</p>
    ${lengthRow(null)}
    <div class="secacts">
      <button class="btn btn-main" id="mcopy">Kopiuj</button>
      <button class="btn" id="mpaste" ${st.clipboard ? "" : "disabled"}>Wklej</button>
      <button class="btn" id="mcut">Przetnij</button>
      <button class="btn" id="mdel">Usuń</button>
    </div>
    <p class="lead">Wklejanie i cięcie: w miejscu, w którym stoi odtwarzanie. Klawisze: Ctrl+C, Ctrl+V, Ctrl+K, Delete.</p>
    <div class="insp-foot">
      <button class="btn" id="undo" ${st.can_undo ? "" : "disabled"}>Cofnij</button>
      <button class="btn" id="mclose">Zamknij</button>
      <span class="hint">Esc odznacza.</span>
    </div>`;
  $("mcopy").onclick = () => copyPicked();
  wireLengths(insp);
  $("mpaste").onclick = () => pasteBlocks();
  $("mcut").onclick = cutBlocks;
  $("mdel").onclick = deleteSelected;
  $("undo").onclick = undo;
  $("mclose").onclick = () => { selected = null; render(); };
}
function panelItem(insp) {
  const it = st.items.find(i => i.id === selected);
  const lane = it.layer === "auto" ? null : laneOf(it.lane);
  const g = lane ? lane.group : "auto";
  const key = lane && keyOf(it.label, lane.group);
  const sw = it.effect === "palette" && (swatchOf(it.label) || it.swatch);
  const len = it.end - it.start;
  insp.innerHTML = `
    <h2><i class="dot-rec" style="background:var(--${g});box-shadow:none" aria-hidden="true"></i>${esc(it.label)}</h2>
    <dl class="facts">
      <dt>Ścieżka</dt><dd>${lane ? laneTitle(lane) : "Automat"}</dd>
      ${key ? `<dt>Klawisz</dt><dd>${key.toUpperCase()}${sw ? ` <i class="sw">${sw.map(c => `<s style="background:${esc(c)}"></s>`).join("")}</i>` : ""}</dd>` : ""}
      <dt>Długość</dt><dd class="num">${secs(len)}</dd>
    </dl>
    ${it.effect === "fade" ? fadeCard(it) : it.effect === "home" ? homeCard(it) : it.effect === "uv" || it.effect === "fog" ? `<div class="card"><h3>Siła</h3><label class="gain"><span>${it.effect === "uv" ? "UV" : "Dym"}</span><input type="range" id="fxlevel" min="10" max="100" step="5" value="${Math.round(it.level * 100)}"><output id="fxlevelv">${Math.round(it.level * 100)}%</output></label>${it.effect === "fog" ? "<p>Leci tylko, gdy gra muzyka: najwyżej 10 s, potem przerwa trzy razy tak długa (do 30 s).</p>" : ""}</div>` : ""}
    ${kindCard(it)}${curveCard(it)}
    ${OFF[it.effect] && !st.allow?.[OFF[it.effect]] ? `<div class="card"><h3>Wyłączone w ustawieniach</h3>
      <p>${it.effect === "strobe" ? "Stroboskop nie jest włączony, więc ten blok świeci bez migania." : it.effect === "fog" ? "Dym nie jest włączony, więc ten blok nic nie robi." : "Lasery nie są włączone, więc ten blok nic nie świeci."} Włącza się to w pliku ustawień, w części „allow”.</p></div>`
      : it.effect === "laser" && it.lamps.some(k => st.lasers_blocked.includes(k)) ? `<div class="card"><h3>Tylko w symulatorze</h3>
      <p>Prawdziwy laser jest zablokowany, dopóki w ustawieniach nie ma dla niego wyglądu (laser_looks). Wiązka na podglądzie jest umowna.</p></div>` : ""}
    <div class="card">
      <h3>Dokładny czas</h3>
      ${g === "accents" || g === "lasers" || g === "fx" || len <= 1 ? lengthRow(len) : ""}
      <div class="times">
        <label for="mfrom">Początek</label><input class="field time" id="mfrom" value="${fmtTime(barToSec(it.start))}" inputmode="decimal" spellcheck="false" autocomplete="off">
        <small id="mfromb"></small>
        <label for="mto">Koniec</label><input class="field time" id="mto" value="${fmtTime(barToSec(it.end))}" inputmode="decimal" spellcheck="false" autocomplete="off">
        <small id="mtob"></small>
        <button class="btn btn-sm" id="mgo">Zastosuj</button>
      </div>
      ${it.effect === "fade" ? "" : `<details class="how"><summary>Jak przesuwać dokładnie</summary><p>Czas wpisuj jako minuty:sekundy, np. 1:32.4. Myszą klocek przyciąga do rytmu i innych klocków, z Shift idzie swobodnie.
        Strzałki ← → przesuwają go o krok siatki, z Shift o jedno uderzenie, z Ctrl o 10 ms.</p></details>`}
    </div>
    ${it.own ? soloCard(it, g) : ""}
    <div class="insp-foot">
      ${lane ? `<button class="btn" id="mcopy">Kopiuj</button><button class="btn" id="mcut" title="Tnie tam, gdzie stoi odtwarzanie (Ctrl+K)">Przetnij</button>` : ""}
      ${st.clipboard ? `<button class="btn" id="mpaste">Wklej</button>` : ""}
      <button class="btn" id="mdel">Usuń</button>
      <button class="btn" id="undo" ${st.can_undo ? "" : "disabled"}>Cofnij</button>
      <button class="btn" id="mclose">Zamknij</button>
      <span class="hint">Delete usuwa, Esc zamyka. Ctrl+klik zaznacza więcej.</span>
    </div>`;
  if ($("fxlevel")) {
    $("fxlevel").oninput = () => { $("fxlevelv").textContent = $("fxlevel").value + "%"; };
    $("fxlevel").onchange = async () => { if (await post("/editor/fx/set", { id: it.id, level: +$("fxlevel").value / 100 })) load(); };
  }
  const grid = { bpm: st.bpm, first_beat: st.first_beat };
  const fields = [["mfrom", "mfromb"], ["mto", "mtob"]];
  const exact = { mfrom: [$("mfrom").value, it.start], mto: [$("mto").value, it.end] };
  let cur = it;                                      // the block as the server last said
  const dirty = id => $(id).value !== exact[id][0];
  panelItem.refresh = fresh => {                     // keep what you typed; the untouched field follows the block
    if (!fresh || fresh.id !== cur.id || !fields.some(([id]) => dirty(id))) return false;
    cur = fresh;
    for (const [id, out] of fields) {
      if (dirty(id)) continue;
      const bar = id === "mfrom" ? fresh.start : fresh.end, text = fmtTime(barToSec(bar));
      $(id).value = text; exact[id] = [text, bar]; $(out).textContent = "";
    }
    return true;
  };
  const read = id => {                               // a field you did not touch keeps its exact value
    if ($(id).value === exact[id][0]) return exact[id][1];
    const sec = parseTime($(id).value); return sec === null ? null : gridSecToBar(grid, sec);
  };
  for (const [id, out] of fields) {
    $(id).oninput = () => {                          // why it is not a time
      const bar = read(id);
      $(id).classList.toggle("bad", bar === null);
      $(out).textContent = bar === null ? "to nie jest czas" : "";
    };
    $(id).onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); $("mgo").click(); } };
  }
  $("mgo").onclick = async () => {
    const a = read("mfrom"), b = read("mto");
    if (a === null || b === null) return flash("Wpisz czas jako minuty:sekundy.milisekundy, np. 01:32.418.");
    if (!(b > a)) return flash("Koniec musi być po początku.");
    if (a === cur.start && b === cur.end) return;
    if (await post("/editor/item/move", { id: cur.id, start: a === cur.start ? a : +a.toFixed(6), end: b === cur.end ? b : +b.toFixed(6) })) {
      exact.mfrom[0] = $("mfrom").value; exact.mto[0] = $("mto").value;   // saved: the panel may follow the block again
      load();
    }
  };
  if (it.own) {
    const set = async body => { if (await post("/editor/item/set", { id: it.id, ...body })) load(); };
    $("msolo").onclick = () => set({ solo: !it.solo });
    $("mgain").oninput = () => { $("mgainv").textContent = `${$("mgain").value}%`; };
    $("mgain").onchange = () => set({ gain: +$("mgain").value / 100 });
  }
  if (it.effect === "fade") wireFade(it);
  if (it.effect === "home") wireHome(it);
  wireKind(it); wireCurve(it);
  wireLengths(insp);
  if ($("mcopy")) { $("mcopy").onclick = () => copyPicked(); $("mcut").onclick = cutBlocks; }
  if ($("mpaste")) $("mpaste").onclick = () => pasteBlocks();
  $("mdel").onclick = deleteSelected;
  $("undo").onclick = undo;
  $("mclose").onclick = () => { selected = null; render(); };
}

function panelSections(insp) {
  const list = st.sections, pick = list.find(s => s.start_bar === secPick);
  const playingSec = hereNow() ? sectionAt(live.bar) : null;
  const focus = pick || playingSec;
  insp.innerHTML = `
    <h2>Sekcje utworu</h2>
    <div class="secacts">${st.undo_take ? `<button class="btn btn-sm" id="undotake">Cofnij całe nagranie</button>` : ""}<button class="btn btn-sm" id="hearsec" title="Szuka przerw i dropów po basie i układa sekcje od nowa">Ułóż z dźwięku</button><button class="btn btn-sm" id="addsec" title="Dzieli sekcję tam, gdzie stoi odtwarzanie">Podziel tutaj</button>
      <button class="btn btn-sm" id="directorMark">Drop w tym miejscu</button><button class="btn btn-sm" id="directorReprises">Warianty powtórek</button></div>
    ${pick ? "" : `<p class="lead">Zmiana działa od razu: automat przelicza się sam, twoje klocki zostają. Ctrl+Z cofa.</p>`}
    ${changedPresets(st.presets_changed)}
    <div class="seclist" id="seclist"></div>
    <div class="card" id="seccard"></div>
    <div id="directorpins">${(st.director_pins || []).map((p, i) => `<button class="btn btn-sm director-pin" data-pin="${i}">Przypięte ${at0(p.start)}–${at0(p.end)} · ${DIRECTOR_GROUP[p.group]}</button>`).join("")}</div>
    ${st.heard_grid ? `<div class="card" id="rytm"><h3>Rytm: ${+st.bpm.toFixed(1)} BPM</h3>
      <p class="lead">Usłyszany z pliku${st.heard_grid.steady ? "" : ". Tempo tego utworu się zmienia, więc światła mogą się rozjeżdżać"}${st.heard_grid.sure ? "." : ", początek taktu jest zgadywany."} Popraw, jeśli światła nie trafiają:</p>
      <div class="secacts">${[["half", "Pół uderzenia dalej"], ["beat", "Uderzenie dalej"], ["double", "Tempo ×2"], ["halve", "Tempo ÷2"]].map(([k, v]) => `<button class="btn btn-sm" data-fix="${k}">${v}</button>`).join("")}</div></div>` : ""}`;
  for (const b of insp.querySelectorAll("[data-fix]")) b.onclick = async () => { b.blur(); if (await post("/editor/grid", { fix: b.dataset.fix })) { await load(); view = fullView(st.bars); render(); } };
  wireChanged(insp);
  $("directorMark").onclick = () => openDirector("drop", sectionAt(visibleBar()));
  $("directorReprises").onclick = () => openDirector("reprises", focus);
  $("directorpins").querySelectorAll("[data-pin]").forEach(b => {
    b.onclick = () => openDirector("pin", null, st.director_pins[+b.dataset.pin]);
  });
  if ($("undotake")) $("undotake").onclick = undoTake;
  const box = $("seclist");
  for (const [i, s] of list.entries()) {
    const r = document.createElement("div");
    r.className = "secrow" + (secPick === s.start_bar ? " sel" : "");
    r.style.setProperty("--c", `var(--sec-${s.kind})`);
    r.innerHTML = `<i aria-hidden="true"></i>
      <button class="pick" aria-pressed="${secPick === s.start_bar}"><b>${KIND[s.kind] || esc(s.kind)}</b><span class="num">${at0(s.start_bar)}–${at0(s.end_bar)}</span></button>
      <select aria-label="rodzaj sekcji">${Object.entries(KIND).map(([k, v]) => `<option value="${k}" ${k === s.kind ? "selected" : ""}>${v}</option>`).join("")}</select>
      <label class="from">od <input class="field" value="${at0(s.start_bar)}" inputmode="decimal" autocomplete="off" aria-label="początek sekcji" ${i ? "" : "disabled"}></label>
      <button class="x" title="Usuń sekcję: jej miejsce zajmie sąsiednia" aria-label="Usuń sekcję" ${list.length > 1 ? "" : "disabled"}>×</button>`;
    r.querySelector(".pick").onclick = () => pickSection(s.start_bar);
    r.querySelector("select").onchange = e => { e.target.blur(); saveSections(setKind(list, i, e.target.value)); };
    timeArrows(r.querySelector("input"), s.start_bar);
    r.querySelector("input").onchange = e => {
      const bar = typedBar(e.target, s.start_bar);
      if (bar === s.start_bar) return;
      const next = bar === null ? null : startAt(list, i, bar);
      e.target.blur();
      if (next) return saveSections(next);
      flash(bar === null ? "Wpisz czas, np. 1:25." : `Początek musi być między ${at0(list[i - 1].start_bar)} a ${at0(s.end_bar)}.`);
      renderPanel(true);
    };
    r.querySelector(".x").onclick = () => saveSections(removeAt(list, i));
    box.append(r);
  }
  $("hearsec").onclick = async () => {
    selected = null;
    if (await post("/editor/sections/hear")) flash("Sekcje ułożone z dźwięku, automat przeliczony. Twoje klocki zostały. Ctrl+Z cofa.", false);
    await load();
  };
  $("addsec").onclick = () => {
    const out = splitAt(list, hereNow() ? live.bar : stillBar());
    out.error ? flash(out.error) : saveSections(out.sections, "Podzielone. Wybierz rodzaj nowej sekcji.");
  };

  const card = $("seccard");
  if (focus) {
    const autoIn = st.items.filter(i => i.layer === "auto" && i.start < focus.end_bar && i.end > focus.start_bar);
    const loops = [...new Set(autoIn.filter(i => i.effect === "autoloop").map(i => i.label))];
    const hits = autoIn.filter(i => i.end - i.start < 0.6).length;
    const own = pick ? st.items.filter(i => i.layer !== "auto" && i.start >= pick.start_bar - 1 / 8 && i.start < pick.end_bar - 1 / 8) : [];
    card.innerHTML = `
      <h3>${pick ? "Wybrana sekcja" : "Teraz gra"}: ${KIND[focus.kind] || esc(focus.kind)}, ${at0(focus.start_bar)}–${at0(focus.end_bar)}</h3>
      <p>Automat w stylu <b>${stylesIn(focus.start_bar, focus.end_bar).map(esc).join(", ") || "–"}</b>${st.auto_mute ? " (wyciszony)" : ""}. Autoloopy: <b>${loops.map(esc).join(", ") || "brak"}</b>${hits ? `. Akcenty automatu: <b>${hits}</b>` : ""}.</p>
      ${pick ? `<div class="secacts"><button class="btn btn-rec" id="recsec" title="Nagrywa tylko ${at0(pick.start_bar)}–${at0(pick.end_bar)}">Nagraj w tej sekcji</button>
        <button class="btn" id="copysec" ${own.length ? "" : "disabled"}>Kopiuj moje klocki (${own.length})</button>
        <button class="btn" id="pastesec" ${st.clipboard ? "" : "disabled"}>Wklej tu${st.clipboard ? ` (${st.clipboard})` : ""}</button></div>
        <div class="secacts"><button class="btn" id="directorPin">Przypnij odcinek</button>
        <button class="btn" id="directorVariant">Wypróbuj wariant</button>
        ${pick.kind === "drop" ? '<button class="btn" id="directorPlayDrop">Odtwórz wejście</button><button class="btn" id="directorMoveDrop">Przesuń drop</button>' : ""}</div>
        ${pick.kind === "drop" && list.filter(s => s.kind === "drop").length > 1 ? `<div class="secacts"><button class="btn" id="directorLink">To jest ten sam refren</button></div>` : ""}
        ${pick.kind === "drop" ? `<div class="secacts"><button class="btn" id="templateSave">Zapisz przejście jako szablon</button>
          <button class="btn" id="templateApply">Użyj szablonu przejścia</button></div>` : ""}
` : ""}`;
    if (pick) {
      $("recsec").onclick = () => recordInSection(pick);
      $("copysec").onclick = () => copyBlocks(own.map(i => i.id), pick.start_bar, "Kliknij sekcję, w której mają być, i „Wklej tu”.");
      $("pastesec").onclick = () => pasteBlocks(pick.start_bar);
      $("directorPin").onclick = () => openDirector("pin", pick);
      $("directorVariant").onclick = () => openDirector("variant", pick);
      if ($("directorMoveDrop")) $("directorMoveDrop").onclick = () => openDirector("drop", pick, null, true);
      if ($("directorPlayDrop")) $("directorPlayDrop").onclick = () => openDirector("listen", pick);
      if ($("directorLink")) $("directorLink").onclick = () => openDirector("link", pick);
      if ($("templateSave")) $("templateSave").onclick = () => openDirector("template-save", pick);
      if ($("templateApply")) $("templateApply").onclick = () => openDirector("template-apply", pick);
    }
  } else {
    card.innerHTML = `<h3>Automat</h3><p>Styl <b>${esc(st.style || "–")}</b>${st.auto_mute ? ", wyciszony" : ""}. Wybierz sekcję, żeby zobaczyć, co w niej gra automat, i nagrać w niej przebieg.</p>`;
  }
}
const DIRECTOR_GROUP = { scene: "Scena", heads: "Głowy", pars: "PAR-y", cob: "COB" };
let director = null;
const directorInput = (name, label, value, step = 1) =>
  `<label>${label} <input class="field" name="${name}" type="number" step="${step}" required value="${value}"></label>`;

// A place in the track is typed as time, like everywhere in Edycja; `data-bar` keeps the exact bar until you change it.
const directorTime = (name, label, bar) =>
  `<label>${label} <input class="field time" name="${name}" data-bar="${bar}" required autocomplete="off" spellcheck="false" value="${fmtTime(barToSec(bar))}"></label>`;
function directorBar(field) {
  if (field.dataset.bar) return Number(field.dataset.bar);
  const sec = parseTime(field.value);
  field.setCustomValidity(sec === null ? "Wpisz czas, na przykład 1:40" : "");
  return sec === null ? null : gridSecToBar(st, sec);
}
function setDirectorBar(field, bar) { field.dataset.bar = bar; field.value = fmtTime(barToSec(bar)); field.setCustomValidity(""); }

function templateFields(section, preview) {
  const drop = section.start_bar, before = st.sections.find(s => s.end_bar === drop);
  const start = before?.kind === "build" ? before.start_bar : Math.max(1, drop - 8);
  const end = Math.min(section.end_bar, drop + 4);
  const fields = [directorTime("start", "Od", start), directorTime("drop", "Wejście", drop), directorTime("end", "Do", end)];
  if (preview) fields.push(directorTime("bar", "Podgląd w", drop));
  return `<div class="secacts">${fields.join("")}</div>`;
}

async function loadTemplates(current) {
  const select = $("directorfields").querySelector("[name=template]");
  const status = $("directorstatus");
  status.textContent = "Wczytuję szablony…";
  const response = await fetch("/editor/rezyseria/templates", { signal: AbortSignal.timeout(10000) }).catch(() => null);
  const data = await response?.json().catch(() => null);
  if (director !== current) return;
  if (!response?.ok || !Array.isArray(data?.templates)) {
    status.textContent = data?.error || "Nie udało się wczytać szablonów.";
    return;
  }
  if (!data.templates.length) {
    status.textContent = "Najpierw zapisz szablon z wybranego dropu.";
    return;
  }
  select.replaceChildren(...data.templates.map(t => new Option(t.name, t.id)));
  select.disabled = false;
  $("directorpreview").disabled = false;
  status.textContent = "";
}

function openDirector(action, section, pin = null, moving = false) {
  if (director) stopDirectorMotion();
  const at = Math.max(1, Math.min(st.bars, Math.round(visibleBar())));
  const start = pin?.start ?? section?.start_bar ?? at;
  const end = pin?.end ?? section?.end_bar ?? Math.min(st.bars + 1, start + 8);
  director = { action, path: st.path, pin, oldStart: moving ? start : null, comparison: null, request: 0,
               anchor: section?.start_bar ?? at, which: "after" };
  $("directorwindows").replaceChildren();
  $("directorwindowlabel").hidden = true;
  $("directortitle").textContent = { pin: pin ? "Edytuj przypięcie" : "Przypnij odcinek", variant: "Wariant odcinka",
    drop: moving ? "Przesuń drop" : "Drop w tym miejscu", reprises: "Warianty powtórek", link: "To jest ten sam refren",
    listen: "Odtwórz wejście",
    "template-save": "Zapisz szablon przejścia", "template-apply": "Użyj szablonu przejścia" }[action];
  const group = `<label>Grupa <select name="group">${Object.entries(DIRECTOR_GROUP).map(([id, label]) =>
    `<option value="${id}" ${(pin?.group || (action === "variant" ? "heads" : "scene")) === id ? "selected" : ""}>${label}</option>`).join("")}</select></label>`;
  const dropStart = moving ? start : at;
  const dropLength = moving ? end - start : Math.max(1, Math.min(8, end - at));
  if (action === "drop") director.previewMarker = dropStart;
  if (action === "template-apply") director.previewMarker = section.start_bar;
  const previewAt = action === "drop" ? dropStart : Math.round(Math.min(st.bars, Math.max(start, Math.min(end - .25, at))) * 16) / 16;
  const bar = action === "pin" ? "" : directorTime("bar", "Podgląd w", previewAt);
  const style = `<label>Styl <select name="style">${[...new Set([...(st.styles || []), ...(st.presets || [])])].map(s =>
    `<option value="${esc(s)}" ${s !== st.style && s === st.styles.find(s => s !== st.style) ? "selected" : ""}>${esc(s)}</option>`).join("")}</select></label>`;
  const fields = {
    pin: `<p>Bloki automatu tej grupy zostaną w wybranym zakresie przy przeliczaniu pokazu. Akcenty z analizy rytmu działają dalej.</p><div class="secacts">${directorTime("start", "Od", start)}${directorTime("end", "Do", end)}${group}</div>`,
    variant: `<p>Wybierz zakres i porównaj jedną chwilę w obu wersjach na scenie. Przypięcia i twoje klocki mają pierwszeństwo.</p><div class="secacts">${directorTime("start", "Od", start)}${directorTime("end", "Do", end)}${group}${style}${bar}</div>`,
    drop: `<p>Drop zacznie się na najbliższym pełnym takcie. Lasery automatu idą za nim, twoje zostają. Możesz dobrać, ile światła przeliczyć przed wejściem i po nim.</p><div class="secacts">${directorTime("start", "Początek", dropStart)}${directorInput("length", "Długość dropu (takty)", dropLength)}${directorInput("before", "Zmień przed (takty)", 1, .0625)}${directorInput("after", "Zmień po (takty)", 2, .0625)}${bar}</div>`,
    reprises: `<p>Podobna melodia łączy powracające dropy. Ich kolejność decyduje o skali świateł.</p><div class="secacts">${bar}</div>`,
    link: `<fieldset><legend>Zaznacz powtórki refrenu</legend><div class="director-links">${st.sections.filter(s => s.kind === "drop").map(s =>
      `<label><input type="checkbox" name="drops" value="${s.start_bar}" ${(st.reprise_links?.find(group => group.includes(start)) || [start]).includes(s.start_bar) ? "checked" : ""}> ${at0(s.start_bar)}</label>`).join("")}</div></fieldset><div class="secacts">${bar}</div>`,
    listen: `<p>Krótki odsłuch wokół ${at0(start)} w symulatorze 3D.</p>`,
  }[action];
  if (action === "template-save") {
    $("directorfields").innerHTML = `<p>Wskaż początek narastania, wejście i koniec odpowiedzi lamp.</p>
      <label>Nazwa <input class="field" name="name" maxlength="80" autocomplete="off" required></label>${templateFields(section, false)}`;
  } else if (action === "template-apply") {
    $("directorfields").innerHTML = `<p>Program dopasuje klocki po obu stronach wejścia. Po przyjęciu możesz poprawić je na osi.</p>
      <label>Szablon <select name="template" required disabled></select></label>${templateFields(section, true)}`;
  } else $("directorfields").innerHTML = fields;
  $("directorstatus").textContent = "";
  $("directorpreview").hidden = ["pin", "template-save", "listen"].includes(action);
  $("directorapply").hidden = action === "listen";
  $("directorpreview").disabled = action === "template-apply";
  $("directorremove").hidden = !pin;
  $("directorapply").textContent = action === "pin" ? "Zapisz przypięcie" : action === "template-save" ? "Zapisz szablon" : "Przyjmij";
  resetDirectorComparison();
  $("director").showModal();
  if (action === "template-apply") loadTemplates(director);
  if (action === "listen") startDirectorMotion(start, true);
}

function resetDirectorComparison() {
  if (!director) return;
  director.request++;
  director.comparison = null;
  stopDirectorMotion();
  $("directorbadge").hidden = true;
  $("directorbefore").hidden = $("directorafter").hidden = true;
  $("directorapply").disabled = !["pin", "template-save"].includes(director.action);
  stillShown = "";
  shown = null;
  showStill();
}

function drawDirector(which) {
  const picture = director?.comparison?.[which];
  if (!picture || !st || director.path !== st.path) return;
  director.which = which;
  $("directorbefore").setAttribute("aria-pressed", String(which === "before"));
  $("directorafter").setAttribute("aria-pressed", String(which === "after"));
  $("directorbadge").hidden = false;
  if (director.motion) directorPlayer.invalidate();
  else paintDirector(picture, director.comparison.bar);
}

function paintDirector(picture, bar) {
  $("directorbadge").textContent = director.action === "listen" ? `Wejście · ${at1(bar)}`
    : `${director.which === "before" ? "Obecny pokaz" : "Nowy wariant"} · ${at1(bar)}`;
  $("directorbadge").hidden = false;
  showPreviewFrame(picture);
}

const directorPlayer = localPreview($("directoraudio"), {
  frame: bar => {
    if (!director?.motion || director.path !== st?.path) return null;
    return director.action === "listen"
      ? `/editor/playlist-review/frame?${new URLSearchParams({ path: director.path, version: "original", bar })}`
      : `/editor/rezyseria/frame?${new URLSearchParams({ path: director.path, token: director.comparison.token, which: director.which, bar })}`;
  },
  draw: picture => { if (director?.motion) paintDirector(picture, picture.bar); },
  failed: text => { $("directorplaystatus").textContent = text; },
  blocked: () => live.onAir,
  playing: on => {
    $("directorplay").textContent = on ? "Wstrzymaj" : "Odtwórz fragment";
    $("directorplay").setAttribute("aria-pressed", String(on));
  },
  position: seconds => { $("directortime").textContent = clock(seconds, true); },
});

function startDirectorMotion(anchor, autoplay = false) {
  const start = Math.max(1, anchor - Math.min(8, 12 * st.bpm / 240));
  const end = Math.min(st.bars + 1, anchor + Math.min(4, 6 * st.bpm / 240));
  const from_s = Math.max(0, barToSec(start)), to_s = barToSec(end);
  $("directormotion").hidden = false;
  $("directorplaystatus").textContent = `${clock(from_s)}–${clock(to_s)}`;
  director.clip = { start, end, from_s, to_s };
  if (autoplay) toggleDirectorPlayback();
}

function offerDirectorWindows(anchors, selected) {
  const distinct = [...new Set(anchors)];
  $("directorwindowlabel").hidden = distinct.length < 2;
  $("directorwindows").replaceChildren(...distinct.map(bar => new Option(at0(bar), String(bar), false, bar === selected)));
}

function toggleDirectorPlayback() {
  if (!director?.clip) return;
  if (!director.motion) {
    director.motion = true;
    beginSimulatorPreview();
    directorPlayer.set(director.clip, `/editor/audio?${new URLSearchParams({ path: director.path })}`);
  }
  directorPlayer.toggle();
}

function stopDirectorMotion() {
  $("directormotion").hidden = true;
  if (!director?.motion) return;
  director.motion = false;
  directorPlayer.set(null);
  endSimulatorPreview();
}

$("directorplay").onclick = toggleDirectorPlayback;
$("directorwindows").onchange = e => {
  const wasPlaying = !$("directoraudio").paused;
  stopDirectorMotion();
  startDirectorMotion(+e.target.value, wasPlaying);
};

async function directorCommand(action) {
  const current = director, form = $("director").querySelector("form");
  if (!current || current.path !== st?.path) return;
  const times = new Map([...form.querySelectorAll("input.time")].map(field => [field.name, field]));
  for (const field of times.values()) directorBar(field);
  if (!form.reportValidity()) return;
  const savingTemplate = current.action === "template-save";
  if (savingTemplate && !form.elements.name.value.trim()) {
    $("directorstatus").textContent = "Wpisz nazwę szablonu.";
    form.elements.name.focus();
    return;
  }
  const seq = ++current.request;
  const formData = new FormData(form);
  const body = { path: current.path, ...Object.fromEntries([...formData].map(([key, value]) =>
    [key, ["group", "style", "template"].includes(key) ? value : key === "name" ? value.trim()
      : times.has(key) ? directorBar(times.get(key)) : Number(value)])) };
  if (current.action === "link") {
    body.drops = formData.getAll("drops").map(Number);
    if (body.drops.length < 2) { $("directorstatus").textContent = "Zaznacz co najmniej dwa dropy."; return; }
  }
  if (current.pin) body.was = current.pin;
  if (current.oldStart !== null) body.old_start = current.oldStart;
  if (current.action === "pin") body.remove = action === "remove";
  else if (!savingTemplate) Object.assign(body, { action, token: current.comparison?.token });
  const operation = { "template-save": "template/save", "template-apply": "template/apply" }[current.action] || current.action;
  const endpoint = `/editor/rezyseria/${operation}`;
  $("directorstatus").textContent = savingTemplate ? "Zapisuję szablon…" : "";
  if (savingTemplate) $("directorapply").disabled = true;
  const { data, error } = await ask(endpoint, body);
  if (director !== current || current.request !== seq || current.path !== st?.path) return;
  if (error) {
    $("directorstatus").textContent = error;
    if (savingTemplate) $("directorapply").disabled = false;
    return;
  }
  if (data.pending) {
    $("directorstatus").textContent = "Trwa analiza melodii. Kliknij „Porównaj” za chwilę.";
    return;
  }
  if (action === "preview") {
    current.comparison = data;
    $("directorstatus").textContent = current.action === "template-apply"
      ? [`Klocki gotowe do dodania: ${data.inserted}.`, data.skipped ? `Pominięto: ${data.skipped}.` : "",
         data.missing ? `Brakujące fragmenty: ${data.missing}.` : "", "Porównaj obie wersje na scenie."].filter(Boolean).join(" ")
      : data.groups
      ? `Rozpoznano ${data.groups.map(g => g.occurrences.map(o => at0(o.start_bar)).join(" → ")).join(" · ")}. Klikaj „Obecny pokaz” i „Nowy wariant” albo zmień czas podglądu.`
      : "Porównaj obie wersje na scenie.";
    $("directorbefore").hidden = $("directorafter").hidden = false;
    $("directorapply").disabled = false;
    drawDirector("after");
    const returns = data.groups?.flatMap(group => group.occurrences.map(part => part.start_bar)) || [];
    const anchor = returns.length ? returns.find(start => start === current.anchor) ?? returns[0]
      : current.previewMarker ?? (current.action === "variant" ? data.bar : current.anchor);
    offerDirectorWindows(returns, anchor);
    startDirectorMotion(anchor);
    return;
  }
  $("director").close();
  if (savingTemplate) return flash(`Zapisano szablon „${data.template.name}”.${data.skipped ? ` Pominięte klocki: ${data.skipped}.` : ""}`, false);
  if (data.start !== undefined) secPick = data.start;
  markSaved(); selected = null; stillShown = ""; load();
}

$("directorfields").oninput = event => {
  const field = event.target;
  if (field.classList.contains("time")) {
    delete field.dataset.bar;
    const bar = directorBar(field);
    if (((director?.action === "drop" && field.name === "start") ||
         (director?.action === "template-apply" && field.name === "drop")) && bar !== null) {
      const preview = field.form.elements.bar;
      const marker = director.action === "drop" ? Math.round(bar) : bar;
      if (directorBar(preview) === director.previewMarker) setDirectorBar(preview, marker);
      director.previewMarker = marker;
    }
  }
  resetDirectorComparison();
};
$("directorpreview").onclick = () => directorCommand("preview");
$("directorbefore").onclick = () => drawDirector("before");
$("directorafter").onclick = () => drawDirector("after");
$("directorapply").onclick = () => directorCommand("apply");
$("directorremove").onclick = () => directorCommand("remove");
$("directorclose").onclick = () => $("director").close();
$("director").querySelector("form").onsubmit = event => {
  event.preventDefault();
  if (["pin", "template-save"].includes(director?.action)) $("directorapply").click();
  else $("directorpreview").click();
};
$("director").addEventListener("close", () => {
  if ($("director").open) return;
  resetDirectorComparison();
  director = null;
});

function pickSection(start) {
  stillAt = null;
  if (preset && !presetDirty()) preset = null;
  secPick = secPick === start ? null : start; selected = null; stylePick = null; disarm();
  render();
}
function recordInSection(s) {
  rec.punch = rec.section = true; rec.from = s.start_bar; rec.to = s.end_bar; selected = null;
  for (const l of recLanes()) armed.add(l.name);
  newTake();
  render();
}
// The big REC: arms one lane of every group at once (heads, colours, accents), so the keys just work.
// Clicked again: stops what is being recorded and disarms everything.
function recLanes() {
  const seen = new Set();
  return st.lanes.filter(l => !noKeys(l.group) && GROUP_TITLE[l.group] && !seen.has(l.group) && seen.add(l.group));   // "Jasność" and "Dom" have no keys
}
function renderRecBig() {
  const b = $("recbig"), on = !!st && armed.size > 0, live = on && st.recording.length > 0;
  b.disabled = !st;
  b.setAttribute("aria-pressed", String(on));
  b.classList.toggle("live", live);
  $("recbiglabel").textContent = live ? "Zakończ nagranie" : on ? "Czeka na muzykę" : "Nagrywaj światła";
  const hint = !on ? "Podczas odtwarzania klawisze świateł zapiszą się na osi."
    : live ? "Kliknij, żeby zakończyć." : recordingNow() ? "Naciśnij klawisz świateł."
      : deskOn() ? "Włącz odtwarzanie." : "Włącz utwór w VirtualDJ.";
  b.title = hint;
  $("recbigtext").textContent = hint;
}
$("recbig").onclick = async () => {
  $("recbig").blur();   // so Space/Enter never toggles it while you play the keys
  if (!st) return;
  if (armed.size) return disarm();
  for (const l of recLanes()) armed.add(l.name);
  newTake();
  selected = null; secPick = null;
  render();
};
// One recording ("Cofnij całe nagranie"): from REC, or from pressing play, to the next of these.
let takeId = "";
function newTake() { takeId = String(Date.now()); }
// Keys go to the recording one after another, each with the moment you pressed it, however long it waited.
const recordings = inTurn();
let recorded = false;                             // something was recorded since the last stop
let refreshRecording;
function refreshAfterRec() {
  clearTimeout(refreshRecording);
  refreshRecording = setTimeout(async () => { await recordings.idle(); load(); }, 120);
}
function sendRec(body) {
  const at = st.path, pressed = performance.now();
  const media = deskHere() && !player.paused ? player.currentTime : undefined;
  recorded = true;
  return recordings(async () => {
    await flushNudge(); await changes.idle();
    return post("/editor/rec", { path: at, ...body, media,
      latency_ms: body.latency_ms + (media === undefined ? Math.round(performance.now() - pressed) : 0) }, true);
  });
}
// Ends what is being recorded, here and in the program: otherwise the last block would go on to the end of the track.
async function endRecording() {
  const at = st.path;
  if (held.size) await releaseAll();
  await saveFaders();
  await recordings.idle();
  if (!recorded && !(st?.path === at && st.recording.length)) return;
  recorded = !await recordings(() => post("/editor/stop", { path: at }));
}
// REC off, whatever turned it off: the big button, closing the panel, picking something else.
function disarm() {
  if (rec.section) rec.punch = rec.section = false;    // "Nagraj w tej sekcji" was for that recording only
  dropPreview();
  if (!armed.size) return Promise.resolve();
  armed.clear();
  return endRecording().then(load);
}
function toggleArm(name) {
  if (!armed.size) newTake();
  armed.has(name) ? armed.delete(name) : armed.add(name);
  if (!armed.size) endRecording().then(load);
  if (armed.size) selected = null; else dropPreview();
  render();
}
async function undo() { dropPreview(); if (st?.recording.length || recorded) await endRecording(); if (await post("/editor/undo")) { selected = null; load(); } }   // block numbers may change
async function redo() { dropPreview(); if (await post("/editor/redo")) { selected = null; load(); } }
async function undoTake() {
  if (await post("/editor/undo", { take: true })) { selected = null; flash("Całe nagranie cofnięte. „Ponów” je przywraca.", false); load(); }
}
// Ctrl+K: cuts the selected blocks (none selected: every block of yours there) where the playhead stands.
async function cutBlocks() {
  let at = hereNow() ? live.bar : stillAt;
  if (!at) return flash("Kliknij na osi czasu miejsce, w którym chcesz przeciąć, i powtórz.");
  const beat = snap(at, 0.25);
  if (live.playing || Math.abs(beat - at) < 0.02) at = beat;       // while it plays: on the beat
  const ids = chosen();
  const done = await post("/editor/items/split", { ids: ids.length ? ids : null, at });
  if (!done) return;
  pick(done.ids); await load();
  flash(done.ids.length > 1 ? `Przecięte w ${at1(at)}: ${klocki(done.ids.length)}. Zaznaczone są drugie części.`
    : `Przecięte w ${at1(at)}. Zaznaczona jest druga część.`, false);
}
let deleting = false;                              // blocks are known by their place: a second Delete before the answer would take a neighbour
async function deleteSelected() {
  if (deleting) return;
  if (selected === null) return flash("Najpierw kliknij blok na osi.");
  const ids = chosen();
  deleting = true;
  try {
  if (await (ids.length > 1 ? post("/editor/items/delete", { ids }) : post("/editor/item/delete", { id: selected }))) { selected = null; await load(); }
  } finally { deleting = false; }
}
// The copy is kept by the program, so it can be pasted into another track too.
const PASTE_HINT = "Przewiń tam, gdzie mają być, i wciśnij Ctrl+V albo „Wklej”.";
async function copyBlocks(ids, anchor = null, next = PASTE_HINT) {
  const done = await post("/editor/items/copy", { ids, anchor });
  if (!done) return false;
  st.clipboard = done.count;
  flash(`Skopiowano ${klocki(done.count)}. ${next}`, false);
  renderPanel(true);
  return true;
}
const notMine = () => mineOnly(chosen()).length < chosen().length;
function copyPicked() {
  if (notMine()) return flash("Kopiować można twoje klocki, nie to, co gra automat.");
  return copyBlocks(chosen());
}
// Ctrl+X: copied and taken out by the program in one go, so nothing you click meanwhile can be taken out instead.
async function cutPicked() {
  if (deleting) return;
  if (notMine()) return flash("Kopiować można twoje klocki, nie to, co gra automat.");
  deleting = true;
  try {
    const done = await post("/editor/items/copy", { ids: chosen(), cut: true });
    if (!done) return;
    selected = null; await load();
    flash(`Skopiowano ${klocki(done.count)}. ${PASTE_HINT}`, false);
  } finally { deleting = false; }
}
// Where Ctrl+V puts the copy: the bar the playhead stands in; without one, right after the originals (null).
const pasteBar = () => hereNow() ? Math.max(1, live.bar) : stillAt || (selected === null ? stillBar() : null);
async function pasteBlocks(at = pasteBar()) {
  if (!st.clipboard) return flash("Nie ma czego wkleić: zaznacz klocki i wciśnij Ctrl+C.");
  const done = await post("/editor/items/paste", { at });
  if (!done) return;
  pick(done.ids); stillAt = null;
  await load();
  const items = st.items.filter(i => done.ids.includes(i.id));
  if (!items.length) return;
  const from = Math.min(...items.map(i => i.start));
  if (from < view.from || from >= view.to) setView(pan(view, from - view.from - (view.to - view.from) * 0.1, st.bars));
  flash(`Wklejono ${klocki(done.ids.length)} od ${at1(from)}.`
    + (done.skipped ? ` Bez ${done.skipped}: ${done.why}.` : ""), !!done.skipped);
}
// Ctrl+click (or Shift): this block joins the selected ones or leaves them.
function togglePick(item) {
  if (item.layer === "auto") return flash("Kilka naraz można zaznaczyć tylko z twoich klocków, nie z automatu.");
  const now = mineOnly(chosen()), has = now.includes(item.id);
  pick(has ? now.filter(id => id !== item.id) : [item.id, ...now]);
  stillAt = null; markPicked(); renderPanel(true); showStill();
}
// Drag over an empty place of the lanes: a frame that selects every block of yours it touches.
function boxPick(e, body) {
  if (e.button !== 0) return;
  e.preventDefault();
  if (tool === "cut") return;
  flushNudge();
  const area = body.getBoundingClientRect(), x0 = e.clientX, y0 = e.clientY, add = e.ctrlKey || e.metaKey || e.shiftKey;
  const base = add ? mineOnly(chosen()) : [], was = chosen(), frame = document.createElement("div");
  frame.className = "tl-box";
  let hits = null;
  dragging = true;
  const move = ev => {
    if (!hits && Math.hypot(ev.clientX - x0, ev.clientY - y0) < 4) return;
    if (!frame.parentElement) document.body.append(frame);
    const x = Math.min(Math.max(ev.clientX, area.left), area.right);
    const l = Math.min(x0, x), r = Math.max(x0, x), t = Math.min(y0, ev.clientY), b = Math.max(y0, ev.clientY);
    Object.assign(frame.style, { left: `${l}px`, top: `${t}px`, width: `${r - l}px`, height: `${b - t}px` });
    hits = [...document.querySelectorAll(".tl-item[data-own]")].filter(el => {
      const q = el.getBoundingClientRect(); return q.left <= r && q.right >= l && q.top <= b && q.bottom >= t;
    }).map(el => +el.dataset.id);
    pick([...new Set([...base, ...hits])]); markPicked();
  };
  const key = ev => { if (ev.key === "Escape") { ev.stopPropagation(); pick(was); hits = hits || []; up(); } };
  const up = ev => {
    if (ev && ev.button !== 0) return;
    removeEventListener("mousemove", move); removeEventListener("mouseup", up); removeEventListener("keydown", key, true);
    frame.remove(); dragging = false;
    if (!hits && !add) selected = null;                // a plain click on an empty place: nothing selected
    if (hits) stillAt = null;
    render();
  };
  addEventListener("mousemove", move); addEventListener("mouseup", up); addEventListener("keydown", key, true);
}
// What a dragged edge snaps to besides whole bars: the edges of your other blocks and of the parts, the playhead.
function snapTargets(moving) {
  const at = hereNow() ? (live.playing ? null : live.bar) : stillAt;
  return [...st.items.filter(i => i.layer !== "auto" && !moving.includes(i.id)).flatMap(i => [i.start, i.end]),
          ...st.sections.flatMap(s => [s.start_bar, s.end_bar]), ...(at ? [at] : [])];
}
const SNAP_PX = 8;
function snapLine(bar) {                             // the line that shows where it caught; null: gone
  $("tlsnap")?.remove();
  if (bar === null || bar < view.from || bar > view.to) return;
  const line = document.createElement("div"); line.className = "tl-snap"; line.id = "tlsnap"; line.style.left = pct(bar);
  $("tlover").append(line);
}
// One of the selected blocks dragged: all of them move by the same number of quarter bars.
function dragMany(e, item) {
  const items = st.items.filter(i => picked.has(i.id)), width = e.currentTarget.parentElement.getBoundingClientRect().width;
  const els = new Map([...document.querySelectorAll(".tl-item[data-id]")].map(el => [+el.dataset.id, el]));
  const x0 = e.clientX, tip = $("tltip"), targets = snapTargets(items.map(i => i.id));
  let delta = 0, moved = false;
  dragging = true;
  const show = () => { for (const i of items) { const el = els.get(i.id); if (el) el.style.left = pct(i.start + delta); } };
  const move = ev => {
    if (!moved && Math.abs(ev.clientX - x0) < 4) return;
    moved = true;
    const perPx = (view.to - view.from) / width, raw = (ev.clientX - x0) * perPx;
    const caught = ev.shiftKey ? null : snapDelta([item.start, item.end], raw, targets, SNAP_PX * perPx);
    delta = groupShift(items, caught ? caught.delta : raw, st.bars, caught || ev.shiftKey ? 0 : snapStep);
    snapLine(caught && delta === caught.delta ? caught.at : null);
    show();
    tip.textContent = `przesuń ${klocki(items.length)}: ${delta < 0 ? "−" : "+"}${secs(delta)}`;
    tip.style.left = pct(item.start + delta); tip.hidden = false;
  };
  const key = ev => { if (ev.key === "Escape") { ev.stopPropagation(); delta = 0; moved = true; show(); up(); } };
  const up = async ev => {
    if (ev && ev.button !== 0) return;
    removeEventListener("mousemove", move); removeEventListener("mouseup", up); removeEventListener("keydown", key, true);
    tip.hidden = true; dragging = false; snapLine(null);
    if (!moved) { pick([item.id]); stillAt = null; return render(); }        // a click: this one alone
    if (delta) { await post("/editor/items/move", { ids: items.map(i => i.id), delta }); load(); }
  };
  addEventListener("mousemove", move); addEventListener("mouseup", up); addEventListener("keydown", key, true);
}

// ---------------------------------------------------------------- parts of the track on the timeline
// Every change goes through /editor/sections: the show's automation is worked out again, your passes stay.
async function saveSections(list, message = "Automat przeliczony, twoje nagrania zostały.") {
  selected = null;                                 // block numbers change when the automation is worked out again
  const done = await post("/editor/sections", { sections: toPost(list) });
  if (done) flash(message, false);
  await load();
  return !!done;
}
function dragBoundary(e, i, body, edge) {
  if (e.button !== 0 || !st) return;
  e.preventDefault(); e.stopPropagation();
  dragging = true;
  const tiles = body.querySelectorAll(".tl-sec"), tip = $("tltip"), from = st.sections[i].start_bar;
  let list = st.sections, cancelled = false;
  const place = () => {
    for (const k of [i - 1, i]) { tiles[k].style.left = pct(list[k].start_bar); tiles[k].style.width = wid(list[k].start_bar, list[k].end_bar); }
    edge.style.left = pct(list[i].start_bar);
    tip.textContent = `granica: ${at1(list[i].start_bar)}`;
    tip.style.left = `${barToFrac(view, list[i].start_bar) * 100}%`; tip.hidden = false;
  };
  const move = ev => {
    const box = body.getBoundingClientRect();
    list = moveBoundary(st.sections, i, fracToBar(view, (ev.clientX - box.left) / box.width), ev.shiftKey ? 4 : 1);
    place();
  };
  const key = ev => { if (ev.key === "Escape") { ev.stopPropagation(); cancelled = true; list = st.sections; place(); up(); } };
  const up = ev => {
    if (ev && ev.type === "mouseup" && ev.button !== 0) return;   // only the left button that started it ends it
    removeEventListener("mousemove", move); removeEventListener("mouseup", up); removeEventListener("keydown", key, true);
    tip.hidden = true; dragging = false;
    if (!cancelled && list[i].start_bar !== from) saveSections(list);
  };
  addEventListener("mousemove", move); addEventListener("mouseup", up); addEventListener("keydown", key, true);
}
// Right click on a part: split here, merge with the next one, change its kind.
function openSecMenu(e, i, bar) {
  closeSecMenu();
  if (dragging) return;
  const s = st.sections[i], last = i === st.sections.length - 1, at = Math.round(bar);
  const m = document.createElement("div"); m.className = "secmenu"; m.id = "secmenu"; m.setAttribute("role", "menu");
  m.setAttribute("aria-label", `Część ${KIND[s.kind] || s.kind}`);
  m.innerHTML = `<button role="menuitem" data-a="split">Podziel tutaj (${at0(at)})</button>
    <button role="menuitem" data-a="merge" ${last ? "disabled" : ""}>Scal z następną${last ? " (to ostatnia)" : ""}</button>
    <button role="menuitem" data-a="remove" ${st.sections.length > 1 ? "" : "disabled"}>Usuń sekcję</button>
    <small>Zmień na</small>
    ${Object.entries(KIND).map(([k, v]) => `<button role="menuitemradio" aria-checked="${k === s.kind}" data-k="${k}"><i style="--c:var(--sec-${k})"></i>${v}</button>`).join("")}`;
  document.body.append(m);
  const r = m.getBoundingClientRect();
  m.style.left = `${Math.min(e.clientX, innerWidth - r.width - 8)}px`;
  m.style.top = `${Math.max(8, Math.min(e.clientY, innerHeight - r.height - 8))}px`;
  m.querySelector("[data-a=split]").onclick = () => {
    const out = splitAt(st.sections, bar); closeSecMenu();
    if (out.error) return flash(out.error);
    saveSections(out.sections);
  };
  m.querySelector("[data-a=merge]").onclick = () => { const out = mergeNext(st.sections, i); closeSecMenu(); if (out) saveSections(out); };
  m.querySelector("[data-a=remove]").onclick = () => { const out = removeAt(st.sections, i); closeSecMenu(); if (out) saveSections(out); };
  for (const b of m.querySelectorAll("[data-k]")) b.onclick = () => {
    closeSecMenu();
    if (b.dataset.k !== s.kind) saveSections(setKind(st.sections, i, b.dataset.k));
  };
  const items = [...m.querySelectorAll("button:not([disabled])")];
  m.onkeydown = ev => {
    const j = items.indexOf(document.activeElement);
    if (ev.key === "ArrowDown" || ev.key === "ArrowUp") { ev.preventDefault(); items[(j + (ev.key === "ArrowDown" ? 1 : items.length - 1)) % items.length].focus(); }
    else if (ev.key === "Escape") { ev.preventDefault(); closeSecMenu(); }
    ev.stopPropagation();                          // keys in the menu never play the lights
  };
  m.addEventListener("focusout", ev => { if (!m.contains(ev.relatedTarget)) closeSecMenu(); });   // Tab out closes it
  items[0].focus();
  setTimeout(() => addEventListener("mousedown", outside, true));
}
function outside(ev) { if (!ev.target.closest?.("#secmenu")) closeSecMenu(); }
function closeSecMenu() { $("secmenu")?.remove(); removeEventListener("mousedown", outside, true); }

// ---------------------------------------------------------------- zoom, scrolling and the playhead
// Ctrl + wheel zooms around the pointer; the wheel alone scrolls a zoomed timeline sideways.
let viewPending = null;
$("tl").closest(".tlwrap").addEventListener("wheel", e => {
  if (!st || !view || dragging) return;
  const body = $("tl").querySelector(".tl-ruler .tl-body"); if (!body) return;
  const dy = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaMode === 2 ? e.deltaY * 400 : e.deltaY;
  const box = body.getBoundingClientRect(), base = viewPending || view;
  if (e.ctrlKey) {
    e.preventDefault();                            // never the browser's own page zoom
    const anchorBar = fracToBar(base, Math.min(1, Math.max(0, (e.clientX - box.left) / box.width)));
    // by how far the wheel turned: one mouse notch (~100) is about 1.2×, a touchpad pinch moves in small steps
    viewPending = zoomAt(base, Math.min(2, Math.max(0.5, Math.exp(dy * 0.0018))), anchorBar, st.bars);
  } else if (zoomed()) {
    e.preventDefault();
    const d = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
    viewPending = pan(base, (d / box.width) * (base.to - base.from), st.bars);
  } else return;
  requestAnimationFrame(() => { if (viewPending) { const v = viewPending; viewPending = null; setView(v); } });
}, { passive: false });

// The playhead's handle: drag to scrub. In Edycja the music follows (paused while you drag, the stage shows
// that moment) and plays on if it played; with VirtualDJ the stage shows the show there.
let headGrab = false;
function grabHead(e) {
  if (e.button !== 0 || !st) return;
  e.preventDefault(); e.stopPropagation();
  const body = $("tl").querySelector(".tl-ruler .tl-body");
  const desk = deskOn(), wasPlaying = desk && !player.paused;
  if (!desk && !stillMode()) return;
  headGrab = true; dragging = true;
  if (wasPlaying) player.pause();
  let last = 0, bar = null;
  const was = desk ? player.currentTime : stillAt;
  const go = () => {
    if (desk) { player.currentTime = Math.max(0, barToSec(bar)); live.bar = bar; placeHead(); }
    else { stillAt = Math.min(st.bars, bar); renderLive(); showStill(); }
  };
  const move = ev => {
    bar = barAtPointer(ev, body);
    if (Date.now() - last >= 80) { last = Date.now(); go(); }
  };
  const key = ev => {                              // Esc: back to where it was
    if (ev.key !== "Escape") return;
    ev.stopPropagation(); bar = null;
    if (desk) player.currentTime = was; else { stillAt = was; renderLive(); showStill(); }
    up();
  };
  const up = ev => {
    if (ev && ev.type === "mouseup" && ev.button !== 0) return;
    removeEventListener("mousemove", move); removeEventListener("mouseup", up); removeEventListener("keydown", key, true);
    headGrab = false; dragging = false;
    if (bar !== null) go();
    if (wasPlaying) player.play().catch(() => null);
  };
  addEventListener("mousemove", move); addEventListener("mouseup", up); addEventListener("keydown", key, true);
}

// ---------------------------------------------------------------- dragging a block
// The middle of a block moves it, 6 px at either end trims that end (on the chosen grid, at least 1/64 of a bar);
// the pointer shows which. Saved through /editor/item/move; Ctrl+Z undoes.
function startDrag(e, item, el) {
  if (e.button !== 0) return;
  e.preventDefault();
  flushNudge();                                      // the arrows' move is sent before this drag's
  if (tool === "cut" || e.altKey) return razor(e, item, el);
  if (e.ctrlKey || e.metaKey || e.shiftKey) return togglePick(item);
  if (chosen().length > 1 && picked.has(item.id)) return dragMany(e, item);
  if (selected !== item.id || picked.size) { pick([item.id]); stillAt = null; showStill(); markPicked(); renderPanel(true); }
  const box = el.parentElement.getBoundingClientRect(), r = el.getBoundingClientRect();
  const mode = edgeAt(e.clientX, r.left, r.width), x0 = e.clientX, short = !el.style.width, tip = $("tltip");
  const targets = snapTargets([item.id]), edges = mode === "move" ? [item.start, item.end] : [item[mode]];
  let next = { start: item.start, end: item.end }, cancelled = false;
  dragging = true;
  const move = ev => {
    if (Math.abs(ev.clientX - x0) < 4) return;      // a click with a twitch is not a drag
    const perPx = (view.to - view.from) / box.width, raw = (ev.clientX - x0) * perPx;
    let caught = ev.shiftKey ? null : snapDelta(edges, raw, targets, SNAP_PX * perPx);   // Shift: free
    if (caught && (mode === "end" ? caught.at <= item.start + 1e-6 : mode === "start" && caught.at >= item.end - 1e-6)) caught = null;   // its own other end
    next = dragItem(item, mode, caught ? caught.delta : raw, st.bars, caught || ev.shiftKey ? 0 : snapStep);
    snapLine(caught && [next.start, next.end].some(b => Math.abs(b - caught.at) < 1e-5) ? caught.at : null);
    el.style.left = pct(next.start);
    if (!short) el.style.width = wid(next.start, next.end);
    tip.textContent = `${mode === "move" ? "przesuń" : "przytnij"}: ${at1(next.start)}–${at1(next.end)}`;
    tip.style.left = pct(mode === "end" ? next.end : next.start); tip.hidden = false;
  };
  const key = ev => {                              // Esc: the block goes back, nothing is saved
    if (ev.key !== "Escape") return;
    ev.stopPropagation(); cancelled = true; next = { start: item.start, end: item.end };
    el.style.left = pct(item.start); if (!short) el.style.width = wid(item.start, item.end);
    up();
  };
  const up = async ev => {
    if (ev && ev.type === "mouseup" && ev.button !== 0) return;
    removeEventListener("mousemove", move); removeEventListener("mouseup", up); removeEventListener("keydown", key, true);
    tip.hidden = true; dragging = false; snapLine(null);
    const changed = !cancelled && (next.start !== item.start || next.end !== item.end);
    if (changed && await post("/editor/item/move", { id: item.id, start: next.start, end: next.end })) load();
    else if (changed) load();
  };
  addEventListener("mousemove", move); addEventListener("mouseup", up); addEventListener("keydown", key, true);
}
function itemCursor(ev, el) {
  if (ev.target.classList.contains("fd")) return;    // a diamond has its own cursor
  const r = el.getBoundingClientRect();
  el.style.cursor = edgeAt(ev.clientX, r.left, r.width) === "move" ? "grab" : "ew-resize";
}

// ---------------------------------------------------------------- recording from the keyboard (unchanged rules)
// A key always lights the stage while Edycja plays the track (paused too: "odsłuch", nothing is recorded);
// it is recorded only when REC is on for its group and the music plays.
const recordingNow = () => deskHere() ? !player.paused : !!st.playing_here;
const audition = async (key, down) => {
  if (!deskOn()) return true;                    // paused and idle too: the key takes the lights back
  const r = await tryOut(key === null ? { clear: true } : { path: st.path, key, down });
  if (r && r.status === 409 && down) {           // refused: say why, and show no chip
    const data = await r.json().catch(() => ({}));
    flash(data.error || "Podgląd tego klawisza teraz nie działa.", false);
    return false;
  }
  return !!r?.ok;
};
const recHeld = new Map();          // key -> lane its press was recorded on (the release goes to the same lane)
let auditioned = {};                // slot -> {label, group}: what the keys show on the stage now (chip "Podgląd klawisza")
function noteAudition(key, down) {
  if (!deskOn()) return;
  const k = st.keys[key], slot = k.kind === "hold" ? key : k.group;
  if (down) auditioned[slot] = { label: k.label, group: k.group };
  else if (k.kind === "hold") delete auditioned[slot];
}
// A colour or a movement you tried stays on the stage over the show. It goes when you stop recording, take a block or
// undo: otherwise nothing you change below it could be seen.
function dropPreview() {
  if (!Object.keys(auditioned).length) return;
  auditioned = {};
  audition(null);
}
$("chips").addEventListener("click", e => { if (e.target.closest("[data-unpreview]")) dropPreview(); });
let pauseHintAt = 0;
const hint = text => { if (Date.now() - pauseHintAt > 4000) { pauseHintAt = Date.now(); flash(text, false); } };
function recBody(key, down, quiet = false, lane = null) {
  const action = st.keys[key];
  lane = lane || st.lanes.find(l => l.group === action.group && armed.has(l.name))?.name;
  if (!lane) { if (!quiet) flash(`Żeby nagrać „${GROUP_PL[action.group]}”, kliknij ● przy nazwie tej ścieżki.`); return null; }
  return { key, down, lane, mode: rec.mode, quantize: rec.quant, latency_ms: rec.latency, take: takeId,
           punch: rec.punch ? [rec.from, rec.to] : null };
}
// The key itself, not the character: Shift or AltGr pressed meanwhile never leaves a key hanging.
const pressedKey = e => /^Key[A-Z]$/.test(e.code) ? e.code.slice(3).toLowerCase() : /^Digit\d$/.test(e.code) ? e.code.slice(5) : e.key.toLowerCase();
// Typing goes to text fields; a focused checkbox or button does not swallow Space and the keys.
const typing = el => el.tagName === "SELECT" || el.tagName === "TEXTAREA" || el.isContentEditable
  || (el.tagName === "INPUT" && !["checkbox", "radio", "button", "submit", "range"].includes(el.type));
addEventListener("keydown", async e => {
  if (document.querySelector("dialog[open]") || $("secmenu")) return;
  if (e.key === "Escape") {
    if (demo) return stopDemo();
    if (tool === "cut") return setTool("pick");
    if (selected !== null || stylePick !== null) { selected = null; stylePick = null; return render(); }
    if (armed.size) { disarm(); render(); return flash("Nagrywanie wyłączone.", false); }
    if (deskHere()) {
      const cleared = audition(null); auditioned = {}; saveFaders();
      if (await cleared) flash("Klawisze zdjęte ze sceny: gra sam pokaz.", false); else flash("Brak połączenia z programem.");
    }
    return;
  }
  if (st && (e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && pressedKey(e) === "z" && !typing(document.activeElement)) {
    e.preventDefault();
    if (!e.repeat) undo();                          // Ctrl+Z: one undo per press, holding it never undoes a series
    return;
  }
  if (st && (e.ctrlKey || e.metaKey) && !e.altKey && pressedKey(e) === (e.shiftKey ? "z" : "y") && !typing(document.activeElement)) {
    e.preventDefault();
    if (!e.repeat) redo();                          // Ctrl+Y or Ctrl+Shift+Z
    return;
  }
  const ctrlKey = st && (e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && !typing(document.activeElement) ? pressedKey(e) : "";
  if (ctrlKey === "k") { e.preventDefault(); if (!e.repeat) cutBlocks(); return; }
  if ("cxva".includes(ctrlKey || "-") && !String(getSelection())) {
    if (ctrlKey === "v" ? !st.clipboard : ctrlKey !== "a" && selected === null) return;
    e.preventDefault();
    if (e.repeat) return;
    if (ctrlKey === "c") copyPicked();
    else if (ctrlKey === "x") cutPicked();
    else if (ctrlKey === "v") pasteBlocks();
    else { pick(st.items.filter(i => i.layer !== "auto").map(i => i.id)); render(); }
    return;
  }
  if (st && selected !== null && (e.key === "ArrowLeft" || e.key === "ArrowRight") && !e.altKey && !e.metaKey
      && !typing(document.activeElement) && document.activeElement?.type !== "range") {
    e.preventDefault();
    const step = e.ctrlKey ? 0.01 * st.bpm / 240 : e.shiftKey ? 0.25 : snapStep && snapStep < 0.0625 ? snapStep : 0.0625;   // 10 ms, a beat, 1/16 of a bar (or the finer grid)
    return nudgeSelected(e.key === "ArrowLeft" ? -step : step);
  }
  if (!st || e.repeat || e.ctrlKey || e.metaKey || e.altKey || typing(document.activeElement)) return;
  const pad = e.target.closest?.("[data-light-key]")?.dataset.lightKey;
  if (pad && (e.key === " " || e.key === "Enter")) {
    e.preventDefault();
    if (!held.has(pad)) {
      padKeys.set(e.code, pad);
      pressLightKey(pad);
    }
    return;
  }
  if (e.key === " " && deskOn()) { e.preventDefault(); document.activeElement?.blur?.(); return togglePlay(); }
  if (e.key === "[" || e.key === "]") { e.preventDefault(); return trimBlocks(e.key === "[" ? "start" : "end"); }
  if ((e.key === "Delete" || e.key === "Backspace") && selected !== null) { e.preventDefault(); return deleteSelected(); }
  if ((e.key === "Delete" || e.key === "Backspace") && styleBlock()) { e.preventDefault(); return deleteStyle(); }
  const key = pressedKey(e);
  if (!st.keys[key]) return;
  e.preventDefault();
  pressLightKey(key);
});
addEventListener("keyup", e => {
  const pad = padKeys.get(e.code);
  if (padKeys.delete(e.code)) {
    e.preventDefault();
    return releaseLightKey(pad);
  }
  const key = pressedKey(e);
  if ([...padPointers.values(), ...padKeys.values()].includes(key)) return;
  releaseLightKey(key);
});

async function pressLightKey(key) {
  if (!st?.keys[key] || held.has(key)) return;
  const at = st.path, action = st.keys[key];
  if (key === "m") fogOn();
  held.add(key); $("key-" + key)?.classList.add("on");
  const shown = key === "m" ? Promise.resolve(false) : audition(key, true);              // the stage first, without waiting for the recording
  const armedHere = st.lanes.some(l => l.group === st.keys[key].group && armed.has(l.name));
  if (armedHere && !recordingNow()) {
    hint("Pauza: klawisze tylko podglądasz, nagrywa się przy graniu.");
  } else if (armedHere && deskHere() && live.bar < 1) {
    hint(`Przed ${at1(1)} nic się nie nagrywa: klawisze tylko podglądasz.`);
  } else if (armedHere && rec.punch && !(live.bar >= rec.from && live.bar < rec.to)) {
    hint(`Nagrywa się tylko fragment ${at0(rec.from)}–${at0(rec.to)}: tu klawisze tylko podglądasz.`);
  } else {
    const body = recBody(key, true, deskOn());     // in Edycja a key without REC is just a preview: no nagging
    if (body) {
      recHeld.set(key, body.lane);
      if (await sendRec(body)) refreshAfterRec();
    }
  }
  // a latched key stays shown after a quick tap; a held one only while still held
  if (await shown && st?.path === at && (held.has(key) || action.kind !== "hold")) noteAudition(key, true);
}
async function releaseLightKey(key) {
  if (!held.has(key)) return;
  if (key === "m") fogOff();
  held.delete(key); $("key-" + key)?.classList.remove("on");
  const lane = recHeld.get(key);
  const recordedPress = recHeld.delete(key);
  if (!st?.keys[key]) return;
  if (key !== "m") { audition(key, false); noteAudition(key, false); }
  if (!recordedPress || st.keys[key].kind !== "hold") return;
  const body = recBody(key, false, true, lane); if (body && await sendRec(body)) refreshAfterRec();
}

// Keep capture on the stable inspector: the whole pad grid can be redrawn while the pointer is down.
const padPointers = new Map(), padKeys = new Map(), pads = $("insp");
pads.addEventListener("pointerdown", e => {
  const key = e.target.closest("[data-light-key]")?.dataset.lightKey;
  if (!key || e.button !== 0 || held.has(key)) return;
  e.preventDefault();
  pads.setPointerCapture(e.pointerId);
  padPointers.set(e.pointerId, key);
  pressLightKey(key);
});
for (const event of ["pointerup", "pointercancel", "lostpointercapture"]) pads.addEventListener(event, e => {
  const key = padPointers.get(e.pointerId);
  if (!padPointers.delete(e.pointerId)) return;
  releaseLightKey(key);
});
pads.addEventListener("click", e => {
  const key = e.target.closest("[data-light-key]")?.dataset.lightKey;
  if (!key || e.detail || held.has(key)) return;
  // Assistive activation without a pointer event counts as a tap.
  pressLightKey(key);
  releaseLightKey(key);
});
// ---------------------------------------------------------------- smoke by hand: held, never recorded in a show
// The same button as in Występ: the server ends it after its longest time and keeps the pause after it.
const panel = (what, body) => fetch(`/panel/${what}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then(r => r.json()).catch(() => ({ ok: false, error: "brak połączenia z programem" }));
let fogPause = 0;
const { start: fogOn, stop: fogOff } = holding(what => panel(what, { name: "fog" }),
  { refused: r => flash(`Dym: ${r.reason || r.error || "nie teraz"}`, false) });
$("fog").addEventListener("pointerdown", e => { if (e.button) return; e.preventDefault(); $("fog").setPointerCapture(e.pointerId); fogOn(); });
for (const end of ["pointerup", "pointercancel", "lostpointercapture", "blur"]) $("fog").addEventListener(end, fogOff);
$("fog").addEventListener("keydown", e => { if ((e.key === " " || e.key === "Enter")) { e.preventDefault(); e.stopPropagation(); if (!e.repeat) fogOn(); } });
$("fog").addEventListener("keyup", e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); fogOff(); } });
$("fog").addEventListener("contextmenu", e => e.preventDefault());
addEventListener("blur", fogOff);
$("foglevel").oninput = () => { $("foglevelv").textContent = $("foglevel").value + "%"; };
$("foglevel").onchange = async () => {
  const r = await fetch("/live/mix", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ fog: +$("foglevel").value / 100 }) }).catch(() => null);
  if (!r?.ok) flash("Nie udało się zmienić siły dymu.");
  $("foglevel").blur();
};
fetch("/live/mix").then(r => r.ok ? r.json() : null).then(r => { if (r) { $("foglevel").value = Math.round(r.mix.fog * 100); $("foglevel").oninput(); } }).catch(() => null);
function renderFog() {
  const h = live.status?.holds?.fog; if (!h) return;
  const b = $("fog"), off = st && !st.allow?.fog, wait = off || !h.on && h.pause_s > 0;
  fogPause = wait && !off ? Math.max(fogPause, h.pause_s) : 0;
  b.classList.toggle("on", h.on); b.classList.toggle("wait", wait); b.setAttribute("aria-disabled", String(wait));
  setText2(b.querySelector("span"), h.on ? `leci, jeszcze ${Math.max(0, h.left_s).toFixed(0)} s` : off ? "Dym wyłączony" : wait ? `przerwa ${Math.ceil(h.pause_s)} s` : "Zadymiaj");
  if (off) b.title = "Dym włącza się w pliku ustawień (allow.fog)";
  b.querySelector("i").style.width = `${100 * (h.on ? Math.max(0, h.left_s) / h.max_s : wait && !off ? h.pause_s / fogPause : 0)}%`;
}
const setText2 = (e, text) => { if (e.textContent !== text) e.textContent = text; };

// Arrows move the selected block: shown at once, saved once you stop pressing (one step of Cofnij for a series).
// Saves the pending arrow move now (before a delete, undo, drag or any other change: block numbers are positions).
function flushNudge() {
  clearTimeout(nudgeSelected.t);
  const n = nudging;
  if (n) {
    nudging = null; dragging = false; $("tltip").hidden = true;
    if (n.ids) {
      if (n.delta) nudgeSaving = post("/editor/items/move", { path: n.path, ids: n.ids, delta: n.delta }, true).finally(() => { nudgeSaving = null; });
    } else if (n.at.start !== n.from.start || n.at.end !== n.from.end)
      nudgeSaving = post("/editor/item/move", { path: n.path, id: n.id, start: n.at.start, end: n.at.end }, true)
        .finally(() => { nudgeSaving = null; });
  }
  return nudgeSaving || Promise.resolve();
}
function nudgeMany(delta) {
  const ids = chosen(), items = st.items.filter(i => picked.has(i.id));
  if (nudging && (String(nudging.ids) !== String(ids) || nudging.path !== path)) flushNudge();
  if (!nudging) nudging = { ids, path, delta: 0 };
  const d = groupShift(items, delta, st.bars, 0);
  nudging.delta = +(nudging.delta + d).toFixed(6);
  dragging = true;
  for (const i of items) { i.start += d; i.end += d; }
  renderTimeline(); renderPanel(true);
  const tip = $("tltip");
  tip.textContent = `przesuń ${klocki(items.length)}: ${nudging.delta < 0 ? "−" : "+"}${secs(nudging.delta)}`;
  tip.style.left = pct(Math.min(...items.map(i => i.start))); tip.hidden = false;
  clearTimeout(nudgeSelected.t);
  nudgeSelected.t = setTimeout(async () => { await flushNudge(); load(); }, 450);
}
function nudgeSelected(delta) {
  if (chosen().length > 1) return nudgeMany(delta);
  const it = st.items.find(i => i.id === selected); if (!it) return;
  if (nudging && (nudging.id !== it.id || nudging.path !== path)) flushNudge();
  if (!nudging) nudging = { id: it.id, path, from: { start: it.start, end: it.end }, at: { start: it.start, end: it.end } };
  nudging.at = nudge(nudging.at, delta, st.bars);
  dragging = true;                                   // no refresh meanwhile: it would put the block back
  it.start = nudging.at.start; it.end = nudging.at.end;
  renderTimeline(); renderPanel(true);
  const tip = $("tltip");
  tip.textContent = `${fmtTime(barToSec(it.start))} – ${fmtTime(barToSec(it.end))}`;
  tip.style.left = pct(it.start); tip.hidden = false;
  clearTimeout(nudgeSelected.t);
  nudgeSelected.t = setTimeout(async () => { await flushNudge(); load(); }, 450);
}
// Leaving the window while holding a key: let go of everything held (the server also caps held keys).
async function releaseAll() {
  for (const id of padPointers.keys()) if (pads.hasPointerCapture(id)) pads.releasePointerCapture(id);
  padPointers.clear();
  padKeys.clear();
  await Promise.all([...held].map(releaseLightKey));
  if (st) load();
}
addEventListener("blur", releaseAll);
addEventListener("blur", () => { if (dragging) dispatchEvent(new MouseEvent("mouseup", { button: 0 })); });   // let go on the other screen: the drag ends here
document.addEventListener("visibilitychange", () => { if (document.visibilityState !== "visible") { fogOff(); releaseAll(); } });

$("ppreview").onclick = async () => { if (await post("/editor/proposal/preview", { on: !st.previewing })) load(); };
$("paccept").onclick = async () => { if (await post("/editor/proposal/accept")) { selected = null; flash("Propozycja przyjęta. „Cofnij” przywraca poprzedni pokaz.", false); load(); } };
$("preject").onclick = async () => { if (await post("/editor/proposal/reject")) { flash("Propozycja odrzucona.", false); load(); } };

// ---------------------------------------------------------------- choosing a track: the VirtualDJ library
const COLS = [["artist", "Wykonawca"], ["title", "Tytuł"], ["bpm", "BPM", "n"], ["key", "Ton."], ["length_s", "Czas", "n"],
              ["play_count", "Grany", "n"], ["last_play", "Ostatnio", "n"], ["first_seen", "Dodany", "n"], ["show", "Pokaz"],
              ["show_edited_at", "Edytowany pokaz", "n"]];
const SHOW_PL = { nagrany: "nagrany", zapisany: "zapisany", wygenerowany: "wygenerowany", brak: "brak" };
const lib = { data: null, at: 0, view: "all", list: null, listName: "", sort: ["artist", 1], rows: [], sel: 0 };
let pickedMusic = "", scanningMusic, addingMusic = false;
let musicFirst = null;
const libraryLoads = newestOnly();
async function loadLibrary() {
  const fresh = libraryLoads();
  const response = await fetch("/editor/library").catch(() => null);
  const data = await response?.json().catch(() => null);
  if (!fresh()) return;
  if (!response?.ok || !data) {
    const message = data?.error || "Nie udało się wczytać biblioteki. Sprawdź połączenie z programem.";
    $("libfoot").textContent = message;
    if (pickedMusic) $("musicstatus").textContent = message;
    return;
  }
  lib.data = data; lib.at = Date.now();
  if ($("library").open) { renderLibNav(); renderLibRows(); renderMusic(); renderReviewEntry(); }
}

let lastReviewPlaylist, reviewStarting = false;
function showPreviewFrame(data) {
  scene?.apply(Uint8Array.from(atob(data.dmx), letter => letter.charCodeAt(0)), true);
  scene?.home(data.home);
  scene?.setLaserDark?.(data.laser_only === true);
}
function beginSimulatorPreview(label = "") {
  playlistPreview = true;
  player.pause();
  if (label) $("reviewbadge").textContent = label;
  $("reviewbadge").hidden = !label;
  document.body.classList.add("playlist-preview");
  scene?.setHaze(null);
}
function endSimulatorPreview() {
  playlistPreview = false;
  $("reviewbadge").hidden = true;
  document.body.classList.remove("playlist-preview");
  stillShown = "";
  shown = null;
  showStill();
}
const review = playlistReview({
  ask,
  applyFrame: showPreviewFrame,
  beginPreview: () => {
    beginSimulatorPreview("Podgląd 3D");
    scene?.apply(new Uint8Array(512), true);
    scene?.home(Object.fromEntries((rig?.home || []).map(lamp => [lamp.key, [0, 0, 0]])));
  },
  endPreview: endSimulatorPreview,
  edit: async (target, window) => {
    if (!await openTrack(target)) return;
    if (window) {
      seekBar(window.start);
      setView(centred(window, st.bars));
    }
  },
  onClose: name => {
    lib.at = 0;
    if (name) {
      lastReviewPlaylist = name;
      $("reviewreturn").hidden = false;
    }
    $("trackbtn").focus();
    load();
  },
  blocked: () => live.onAir,
});

function renderReviewEntry() {
  const playlist = lib.view === "playlist" && lib.listName;
  $("reviewentry").hidden = !playlist;
  $("reviewplaylist").textContent = playlist || "";
}
async function openPlaylistReview(name, resume = false) {
  if (reviewStarting) return;
  reviewStarting = true;
  try {
    if (demo) stopDemo();
    if (st) {
      await settle();
      if (st?.recording.length || tapes.size()) return flash("Najpierw zakończ otwarte nagranie i zapisz zmiany.");
      armed.clear();
      rec.section = rec.punch = false;
      renderRecBig();
    }
    if ($("library").open) closeLibrary();
    await review.open(name, { resume });
  } finally { reviewStarting = false; }
}
$("reviewstart").onclick = () => {
  if (lib.view !== "playlist" || !lib.listName) return;
  openPlaylistReview(lib.listName);
};
$("reviewreturn").onclick = () => { if (lastReviewPlaylist) openPlaylistReview(lastReviewPlaylist, true); };

async function openLibrary() {
  if (!$("library").open) $("library").showModal();
  $("libq").focus();
  if (!lib.data || Date.now() - lib.at > 30000 || pickedMusic || lib.data.music?.scanning) {
    if (!lib.data) $("libfoot").textContent = "Wczytuję bibliotekę…";
    await loadLibrary();
  } else { renderLibNav(); renderLibRows(); renderMusic(); renderReviewEntry(); }
}
function closeLibrary() { $("library").close(); $("trackbtn").focus(); }
function renderMusic() {
  clearTimeout(scanningMusic);
  if (addingMusic) return;
  const status = lib.data.music;
  if (pickedMusic) {
    const root = norm(pickedMusic).replace(/\\+$/, "") + "\\";
    musicFirst = lib.data.tracks.find(track => track.has_grid && norm(track.path).startsWith(root)) || null;
    $("musicfirst").hidden = !musicFirst;
    $("musicfirst").textContent = musicFirst ? `Otwórz: ${musicFirst.title || "pierwszy utwór"}` : "Otwórz pierwszy utwór";
    $("musicstatus").textContent = status?.error || (status?.scanning
      ? status.left > 0 ? `Analizuję muzykę. Pozostało plików: ${status.left}.` : "Szukam muzyki w folderze…"
      : musicFirst ? "Folder jest w bibliotece. Otwórz utwór i naciśnij ▶ w Edycji."
      : "Folder dodany, ale brak utworu gotowego do odtworzenia. Sprawdź pliki MP3, WAV, FLAC, AIFF lub OGG.");
  }
  if (status?.scanning && $("library").open) scanningMusic = setTimeout(loadLibrary, 1400);
}
async function addMusic(body) {
  if (addingMusic) return;
  addingMusic = true;
  $("musicadd").disabled = $("musicpick").disabled = true;
  $("musicstatus").textContent = body.pick ? "Wybierz folder w oknie Windows." : "Sprawdzam folder…";
  $("musicfirst").hidden = true;
  const response = await fetch("/editor/library/music", {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  }).catch(() => null);
  const data = await response?.json().catch(() => null);
  addingMusic = false;
  $("musicadd").disabled = $("musicpick").disabled = false;
  if (!response?.ok || !data?.ok) {
    $("musicstatus").textContent = data?.error || "Brak połączenia z programem.";
    return;
  }
  if (data.cancelled) { $("musicstatus").textContent = "Anulowano wybór folderu."; return; }
  pickedMusic = data.folder;
  $("musicfolder").value = "";
  $("libq").value = "";
  lib.view = "all"; lib.listName = ""; lib.list = null; lib.sort = ["artist", 1]; lib.sel = 0;
  $("musicstatus").textContent = "Folder zapisany. Sprawdzam utwory…";
  await loadLibrary();
}
function renderLibNav() {
  const d = lib.data, day = n => esc(n.split("/").pop().split("-").reverse().join("."));
  const recent = new Set(d.sessions.map(s => s.name)), older = d.history.filter(n => !recent.has(n));
  const gone = d.tracks.filter(t => t.gone).length, wasOpen = $("libnav").querySelector("details")?.open;
  const item = (view, label, extra = "", name = "") =>
    `<button data-view="${view}" data-name="${esc(name)}" aria-current="${lib.view === view && lib.listName === name}">${label}${extra}</button>`;
  $("libnav").innerHTML = item("all", "Wszystkie", `<small>${d.tracks.length - gone}</small>`) + item("added", "Ostatnio dodane")
    + item("played", "Ostatnio grane") + item("noshow", "Bez pokazu")
    + (d.sessions.length ? `<h3>Ostatnie sesje</h3>` + (d.sessions.length > 1 ? item("recent", `${d.sessions.length} ostatnich razem`) : "")
      + d.sessions.map(s => item("history", day(s.name), `<small>${s.paths.length}</small>`, s.name)).join("") : "")
    + (d.playlists.length ? `<h3>Playlisty</h3>` + d.playlists.map(n => item("playlist", esc(n), "", n)).join("") : "")
    + (older.length ? `<details${wasOpen || older.includes(lib.listName) ? " open" : ""}><summary>Starsze sesje <small>${older.length}</small></summary>` + older.map(n => item("history", day(n), "", n)).join("") + `</details>` : "")
    + (gone ? item("gone", "Bez pliku na dysku", `<small>${gone}</small>`) : "");
  for (const b of $("libnav").querySelectorAll("button")) b.onclick = () => pickView(b.dataset.view, b.dataset.name);
}
async function pickView(view, name = "") {
  lib.view = view; lib.listName = name; lib.list = null; lib.sel = 0; lib.picked = false;
  renderReviewEntry();
  lib.sort = { added: ["first_seen", -1], played: ["last_play", -1], playlist: [null, 1], history: [null, 1], recent: [null, 1] }[view] || ["artist", 1];
  if (view === "recent") lib.list = together(lib.data.sessions);
  if (view === "playlist" || view === "history") {
    const r = await fetch(`/editor/library/list?kind=${view}&name=${encodeURIComponent(name)}`).then(x => x.ok ? x.json() : null).catch(() => null);
    if (lib.view !== view || lib.listName !== name) return;
    lib.list = r ? r.paths : [];
  }
  renderLibNav(); $("libtable").scrollTop = 0; renderLibRows();
  $("libq").focus();                       // the clicked button was redrawn: typing and the arrows go on from the search box
}
function renderLibRows() {
  if (!lib.data) return;                   // typed before the library came: openLibrary draws it with this text
  const view = lib.list ? "list" : lib.view;
  let rows = filterTracks(lib.data.tracks, { view, list: lib.list, q: $("libq").value });
  if (lib.sort[0]) rows = sortTracks(rows, lib.sort[0], lib.sort[1]);
  if (!lib.picked) rows = bestFirst(rows, $("libq").value);        // until you choose a column yourself
  lib.rows = rows;
  $("libhead").innerHTML = COLS.map(([k, label, cls]) => `<th class="${cls || ""}" scope="col"${lib.sort[0] === k ? ` aria-sort="${lib.sort[1] > 0 ? "ascending" : "descending"}"` : ""}><button data-col="${k}">${label}${lib.sort[0] === k ? (lib.sort[1] > 0 ? " ▲" : " ▼") : ""}</button></th>`).join("");
  for (const b of $("libhead").querySelectorAll("button")) b.onclick = () => {
    const k = b.dataset.col, numeric = COLS.find(c => c[0] === k)[2];
    lib.sort = [k, lib.sort[0] === k ? -lib.sort[1] : numeric ? -1 : 1]; lib.picked = true; $("libtable").scrollTop = 0; renderLibRows();
  };
  $("librows").innerHTML = "";
  moreRows();
  const q = $("libq").value.trim(), n = rows.length, few = n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14);
  $("libempty").hidden = n > 0;
  if (!n) {
    $("libempty").textContent = q ? `Nic nie pasuje do „${q}”${lib.view === "all" ? "." : " na tej liście."}` : "Ta lista jest pusta.";
    if (q && lib.view !== "all") {
      const all = Object.assign(document.createElement("button"), { className: "btn", textContent: "Szukaj we wszystkich" });
      all.onclick = () => pickView("all"); $("libempty").append(all);
    }
  }
  const away = lib.data.away.map(p => p.slice(0, 2)).join(" i ");
  $("libfoot").textContent = `${n} ${n === 1 ? "utwór" : few ? "utwory" : "utworów"}. `
    + (away ? `Nie widzę bazy VirtualDJ na dysku ${away} Podłącz go, a utwory dojdą same.` : "Dwuklik albo Enter otwiera utwór w Edycji. Strzałki wybierają.");
  selectRow(Math.min(lib.sel, n - 1), false);
}
/** Draws the next rows of the list: a long one grows as you scroll. */
function moreRows() {
  const from = $("librows").children.length, here = st && st.path.toLowerCase();
  $("librows").insertAdjacentHTML("beforeend", lib.rows.slice(from, from + 300).map((t, k) => {
    const i = from + k, off = t.missing || t.gone || !t.has_grid;
    const why = t.missing ? "nie ma go w bazie VirtualDJ" : t.gone ? `nie ma pliku ${t.path}` : !t.has_grid ? "nie ma siatki beatów: przeanalizuj go w VirtualDJ" : "";
    const edited = Number.isFinite(t.show_edited_at), editDate = edited ? new Date(t.show_edited_at * 1000) : null;
    return `<tr tabindex="-1" data-i="${i}" class="${off ? "dim" : ""}${t.path.toLowerCase() === here ? " here" : ""}" title="${esc(why || t.path)}">
      <td>${esc(t.artist || "")}</td><td>${esc(t.title || "")}</td><td class="n">${t.bpm ?? "—"}</td><td>${esc(t.key || "")}</td>
      <td class="n">${fmtLen(t.length_s)}</td><td class="n">${t.play_count ? t.play_count + "×" : "—"}</td>
      <td class="n">${fmtDate(t.last_play)}</td><td class="n">${fmtDate(t.first_seen)}</td>
      <td>${t.missing ? "—" : `<span class="st st-${t.show}"><i aria-hidden="true"></i>${SHOW_PL[t.show] || ""}</span>`}</td>
      <td class="n${edited ? "" : " missing-date"}"${edited ? ` title="${esc(editDate.toLocaleString("pl-PL"))}"` : ""}>${fmtEdited(t.show_edited_at)}</td></tr>`;
  }).join(""));
}
function selectRow(i, focus = true) {
  while (i >= $("librows").children.length && $("librows").children.length < lib.rows.length) moreRows();
  lib.sel = Math.max(0, Math.min(i, $("librows").children.length - 1));
  const rows = $("librows").children;
  for (const tr of rows) tr.classList.toggle("sel", +tr.dataset.i === lib.sel);
  if (focus && rows[lib.sel]) rows[lib.sel].scrollIntoView({ block: "nearest" });
}
function openRow(i) {
  const t = lib.rows[i]; if (!t) return;
  if (t.missing) return flash("Tego utworu nie ma w bazie VirtualDJ: dodaj go do VirtualDJ i przeanalizuj.");
  if (!t.has_grid) return flash("Ten utwór nie ma siatki beatów: przeanalizuj go w VirtualDJ, potem wróć.");
  closeLibrary();
  openTrack(t.path);
}
async function openTrack(p) {
  if (st && norm(p) !== norm(st.path) && !await mayLeave()) return false;
  path = p; source = "desk"; await load();
  return !!st && norm(st.path) === norm(p);
}

// ---------------------------------------------------------------- keep the changes?
// Every change is saved at once; leaving the track asks whether they stay. "Odrzuć" goes back to the show from before
// the first change since you last decided (Cofnij still brings them back).
const changedSince = c => { const [day, time] = c.since.split("T"), now = new Date(), d2 = n => String(n).padStart(2, "0");
  return day === `${now.getFullYear()}-${d2(now.getMonth() + 1)}-${d2(now.getDate())}` ? `od ${time}` : `z ${day.split("-").reverse().join(".")}`; };
/** Asks about one track: "keep", "drop" or "stay" (also Esc). */
function askKeep(name, text, stay) {
  const box = $("leave");
  $("leavetitle").textContent = `Zachować zmiany w „${name}”?`; $("leavetext").textContent = text; $("lstay").textContent = stay;
  return new Promise(done => {
    let answer = "stay";
    for (const [id, value] of [["lkeep", "keep"], ["ldrop", "drop"], ["lstay", "stay"]]) $(id).onclick = () => { answer = value; box.close(); };
    box.onclose = () => done(answer);
    box.showModal(); $("lkeep").focus();
  });
}
async function settle() {                              // what is still on its way to the show
  await endRecording();
  await flushNudge(); await changes.idle(); await Promise.all(flying);
  await load();
}
let asking = false;
/** Before leaving the track (another one, another page): true when you may go. */
async function mayLeave(stay = "Zostań w utworze") {
  if (!st) return true;
  if (asking) return false;
  asking = true;
  try {
    await settle();
    if (tapes.size()) { flash("Ruch suwaków jeszcze niezapisany: program nie odpowiada."); return false; }
    if (!st || !st.changed) return true;
    const answer = await askKeep(bare(st.name), (st.changed ? `Ten pokaz jest zmieniany ${changedSince(st.changed)}. „Odrzuć” wraca do tego, co było przedtem.` : ""), stay);
    if (answer === "keep") {
      return !!await post("/editor/keep");
    }
    if (answer !== "drop") return false;
    selected = null;
    if (st.changed && !await post("/editor/discard")) return false;
    await load();
    flash("Zmiany odrzucone, wrócił poprzedni pokaz. „Cofnij” je przywraca.", false);
    return true;
  } finally { asking = false; }
}
$("changes").onclick = () => mayLeave("Jeszcze nie teraz").then(() => load());
let going = false;                                     // you have answered: the browser need not ask again
for (const a of document.querySelectorAll('header a[href]:not([aria-selected="true"]), #pwarn a[href]')) a.addEventListener("click", async e => {
  if (e.ctrlKey || e.metaKey || e.shiftKey || e.button || !st) return;      // a new tab: this one stays
  e.preventDefault();
  if (await mayLeave()) { going = true; location.href = a.href; }
});
// Closing the window: the browser asks in its own words; stay, and our question is there.
addEventListener("beforeunload", e => {
  if (going || !st || !(st.changed || tapes.size())) return;
  e.preventDefault(); e.returnValue = "";
  setTimeout(() => mayLeave(), 300);
});
// Closed without an answer: asked once when the program is opened again.
async function askLeftovers() {
  if (sessionStorage.getItem("edytor.asked")) return;
  sessionStorage.setItem("edytor.asked", "1");
  const r = await fetch("/editor/changes").then(x => x.ok ? x.json() : null).catch(() => null);
  for (const c of r?.changes || []) {
    const answer = await askKeep(bare(c.name), `Zmiany ${changedSince(c)} zostały bez decyzji. Są zapisane i grają. „Odrzuć” wraca do tego, co było przedtem.`, "Zdecyduję później");
    if (answer === "stay") break;
    await post(answer === "keep" ? "/editor/keep" : "/editor/discard", { path: c.path });
  }
  await load();
}
$("trackbtn").onclick = openLibrary;
$("libtable").addEventListener("scroll", () => {
  const box = $("libtable");
  if (box.scrollTop + box.clientHeight > box.scrollHeight - 1200 && $("librows").children.length < lib.rows.length) moreRows();
}, { passive: true });
$("librows").addEventListener("click", e => { const tr = e.target.closest("tr"); if (tr) selectRow(+tr.dataset.i, false); });
$("librows").addEventListener("dblclick", e => { const tr = e.target.closest("tr"); if (tr) openRow(+tr.dataset.i); });
$("libclose").onclick = closeLibrary;
$("musicform").onsubmit = e => { e.preventDefault(); addMusic({ folder: $("musicfolder").value }); };
$("musicpick").onclick = () => addMusic({ pick: true });
$("musicfirst").onclick = () => {
  if (!musicFirst) return;
  closeLibrary();
  openTrack(musicFirst.path);
};
$("library").addEventListener("close", () => clearTimeout(scanningMusic));
$("library").addEventListener("click", e => { if (e.target === $("library")) closeLibrary(); });
$("playing").onclick = async () => { closeLibrary(); if (await mayLeave()) { path = null; source = "vdj"; load(); } };
$("libq").addEventListener("input", () => { clearTimeout($("libq").t); $("libq").t = setTimeout(() => { lib.sel = 0; $("libtable").scrollTop = 0; renderLibRows(); }, 120); });
$("library").addEventListener("keydown", e => {
  if ((e.key === "ArrowDown" || e.key === "ArrowUp") && !e.target.closest?.("#libmusic")) { e.preventDefault(); selectRow(lib.sel + (e.key === "ArrowDown" ? 1 : -1)); }
  else if (e.key === "Enter" && (e.target === $("libq") || e.target.closest?.("#librows"))) { e.preventDefault(); openRow(lib.sel); }
});

// ---------------------------------------------------------------- 3D stage and live position
let scene = null;
const rig = await fetch("/live/rig.json", { signal: AbortSignal.timeout(10000) }).then(r => r.ok ? r.json() : null).catch(() => null);
try {
  if (rig && typeof THREE !== "undefined") {
    scene = createScene(rig, $("view"));
    new ResizeObserver(() => scene.resize()).observe($("view"));
    scene.resize();
  }
} catch (error) {
  console.warn("Nie udało się uruchomić sceny 3D.", error);
}
if (!scene) flash("Nie wczytała się scena 3D. Edycja pokazu jest dostępna.");
for (const b of document.querySelectorAll("[data-grade]")) b.onclick = () => {
  scene?.setLook?.(b.dataset.grade);
  for (const other of document.querySelectorAll("[data-grade]")) other.setAttribute("aria-pressed", String(other === b));
};

function startDemo() {
  if (!scene || st || playlistPreview || live.onAir) return;
  const audio = new Audio("/editor/demo-audio");
  const current = demo = { audio, silentAt: null, next: 0 };
  document.body.classList.add("demo");
  $("showdemo").textContent = "Zakończ demo";
  $("reviewbadge").textContent = "Wczytuję demo 3D…";
  $("reviewbadge").hidden = false;
  scene.apply(new Uint8Array(512), true);
  scene.home({});
  scene.setLaserDark?.(false);
  scene.setHaze(.35);
  audio.volume = .65;
  const silent = () => {
    if (demo !== current || current.silentAt !== null) return;
    clearTimeout(current.wait);
    current.silentAt = performance.now();
    releaseDemoAudio(audio);
    $("reviewbadge").textContent = "Demo 3D · bez dźwięku";
  };
  audio.addEventListener("playing", () => {
    if (demo !== current || current.silentAt !== null) return;
    clearTimeout(current.wait);
    $("reviewbadge").textContent = "Demo 3D · dźwięk";
  }, { once: true });
  audio.addEventListener("error", silent, { once: true });
  audio.addEventListener("ended", () => { if (demo === current) stopDemo(); }, { once: true });
  current.wait = setTimeout(silent, 6000);
  audio.play().catch(silent);
}
function releaseDemoAudio(audio) {
  audio.pause();
  if (!audio.hasAttribute("src")) return;
  audio.removeAttribute("src");
  audio.load();
}
function stopDemo() {
  if (!demo) return;
  const { audio, wait } = demo;
  demo = null;
  clearTimeout(wait);
  releaseDemoAudio(audio);
  document.body.classList.remove("demo");
  if ($("showdemo")) $("showdemo").textContent = "Zobacz demo 3D";
  $("reviewbadge").hidden = true;
  scene?.setHaze(null);
  shown = null;
}
addEventListener("pagehide", stopDemo);

const DEMO_AUDIO_CUES = { build: 3, dark: 5.94, drop: 6.05, tail: 18.3, end: 20 };
const DEMO_SILENT_CUES = { build: 4, dark: 7.7, drop: 8, tail: 10.8, end: 12 };
function demoFrame(now) {
  if (now < demo.next) return;
  demo.next = now + 1000 / 30;
  const silent = demo.silentAt !== null, cue = silent ? DEMO_SILENT_CUES : DEMO_AUDIO_CUES;
  const t = silent ? (now - demo.silentAt) / 1000 : demo.audio.currentTime;
  if (t >= cue.end) { stopDemo(); return; }
  const dmx = new Uint8Array(512);
  const write = (ch, key, value) => { if (ch[key]) dmx[ch[key] - 1] = Math.round(value); };
  const building = t >= cue.build && t < cue.dark, dropped = t >= cue.drop;
  const build = building ? (t - cue.build) / (cue.dark - cue.build) : 0;
  const dark = t >= cue.dark && t < cue.drop;
  const fade = dark ? 0 : t < cue.tail ? 1 : (cue.end - t) / (cue.end - cue.tail);
  const hit = dropped ? Math.max(0, 1 - (t - cue.drop) / .25) : 0;
  for (const [i, lamp] of rig.fixtures.entries()) {
    const ch = lamp.channels;
    const shade = .5 + .5 * Math.sin(t * (dropped ? 3.7 : 2) + i * .8);
    const level = Math.min(1, (dropped ? .78 : .18 + .55 * build) * (.35 + .65 * shade) + hit * .72) * fade;
    if (lamp.kind === "head") {
      const pan = 29000 + Math.round(5000 * Math.sin(t * .7 + i)), tilt = 28000 + Math.round(2800 * Math.sin(t * .9 + i * .7));
      write(ch, "dimmer", level * 255 * Math.min(1, Math.max(0, t - 1.8) / 1.5));
      write(ch, "shutter", dark ? 0 : rig.calibration.head.shutter_open);
      write(ch, "pan", pan >> 8); write(ch, "pan_fine", pan & 255); write(ch, "tilt", tilt >> 8); write(ch, "tilt_fine", tilt & 255);
      write(ch, "color_wheel", rig.calibration.head.wheel[dropped ? "white" : (i % 2 ? "blue" : "magenta")] || 0);
    } else if (lamp.kind === "par" || lamp.kind === "par_uv") {
      write(ch, "intensity", level * 255); write(ch, "red", dropped ? 235 : 35 + 120 * shade);
      write(ch, "green", dropped ? 125 + 105 * hit : 30 + 70 * (1 - shade)); write(ch, "blue", 255);
    } else if (lamp.kind === "cob" && dropped) {
      write(ch, "intensity", Math.min(255, level * 85 + hit * 150));
    }
  }
  scene.apply(dmx);
}
for (const b of document.querySelectorAll(".ov-views [data-view]")) b.onclick = () => {
  if (!scene) return;
  scene.show(b.dataset.view);
  for (const o of document.querySelectorAll(".ov-views [data-view]")) o.setAttribute("aria-pressed", o === b);
};
$("full").onclick = () => document.fullscreenElement ? document.exitFullscreen() : $("monitor").requestFullscreen?.();
document.addEventListener("fullscreenchange", () => { $("full").setAttribute("aria-pressed", !!document.fullscreenElement); scene?.resize(); });

function renderLive() {
  if (!st) return;
  const here = hereNow(), still = !here && stillMode();
  const viewBar = here ? live.bar : still ? stillBar() : null;
  // section on the stage
  const sec = viewBar ? sectionAt(viewBar) : null;
  const ov = $("ovsec");
  if (sec) {
    ov.className = "ov ov-sec"; ov.style.setProperty("--hi", `var(--hi-${sec.kind})`);
    setText("secname", KIND[sec.kind] || sec.kind);
    setText("secmeta", here ? `${at0(sec.start_bar)}–${at0(sec.end_bar)}`
                            : `podgląd pokazu w ${at1(viewBar)}${live.lamps ? ", lampy teraz tego nie grają" : ""}. Kliknij oś, żeby zobaczyć inne miejsce`);
  } else {
    ov.className = "ov ov-sec idle";
    setText("secname", here || st.playing_here ? "Początek utworu" : "Scena pokazuje to, co gra teraz");
    setText("secmeta", here ? `nagrywanie i światła ruszają od ${at1(1)}` : st.playing_here ? "" : live.onAir ? "VirtualDJ gra inny utwór" : "VirtualDJ nic nie gra");
  }
  // what comes next, and when
  const showNext = here && live.playing;
  $("ovnext").hidden = !showNext;
  if (showNext) {
    const next = st.sections.find(s => s.start_bar > live.bar);
    setText("nextlbl", "potem");
    setText("nexttext", next ? `${KIND[next.kind] || next.kind} o ${at0(next.start_bar)}` : `Koniec o ${at0(st.bars + 1)}`);
  }
  // strip: time
  const total = barToSec(st.bars + 1);
  $("stime").innerHTML = `${here ? clock(live.t, true) : "–:–"}<small>/ ${clock(total)}</small>`;
  // what lights now
  const chips = [];
  if (live.status) for (const [name, h] of Object.entries(live.status.holds || {}))
    if (h.on) chips.push(`<span class="chip hot"><i style="--c:var(--play)"></i>${HOLD_NAMES[name] || esc(name)}</span>`);
  if (live.status?.quiet) chips.push(`<span class="chip hot" title="Włączone w Występie"><i style="--c:var(--play)"></i>cisza do dropu</span>`);
  if (viewBar) {
    const at = i => i.start <= viewBar && i.end > viewBar;
    const loop = !st.auto_mute && st.items.find(i => i.layer === "auto" && i.effect === "autoloop" && at(i));
    if (loop) chips.push(`<span class="chip"><i style="--c:var(--auto)"></i>Automat: ${esc(loop.label)}</span>`);
    for (const l of st.lanes) {
      if (silenced(l)) continue;
      const it = st.items.find(i => i.lane === l.name && at(i) && i.end - i.start >= 0.6);
      if (!it) continue;
      const sw = it.effect === "palette" && (swatchOf(it.label) || it.swatch);
      chips.push(sw ? `<span class="chip"><span class="sw">${sw.map(c => `<s style="background:${esc(c)}"></s>`).join("")}</span>${esc(it.label)}</span>`
                    : `<span class="chip"><i style="--c:var(--${l.group})"></i>${l.group === "fade" || l.group === "lasers" || !GROUP_TITLE[l.group] ? "" : GROUP_TITLE[l.group] + ": "}${esc(it.label)}</span>`);
    }
  }
  if (deskHere()) for (const a of Object.values(auditioned))
    chips.push(`<button class="chip hot" data-unpreview="" title="Zasłania pokaz. Kliknij, żeby zdjąć"><i style="--c:var(--${a.group})"></i>Podgląd klawisza: ${esc(a.label)} ×</button>`);
  const html = chips.join("");
  if ($("chips").innerHTML !== html) $("chips").innerHTML = html;
  // current section outline on the timeline
  for (const b of document.querySelectorAll(".tl-sec")) b.classList.toggle("now", !!sec && b.style.left === pct(sec.start_bar));
  placeHead();
}
function setText(id, text) { if ($(id).textContent !== text) $(id).textContent = text; }

// ---------------------------------------------------------------- Edycja's own player
const player = $("player");
let deskHad = false;                // Edycja had the lights since this track was opened
const barAt = sec => 1 + (sec - st.first_beat) * st.bpm / 240 + 1e-6;   // the browser trims currentTime to µs
function syncPlayer() {
  if (!deskOn()) { if (!player.paused) player.pause(); return; }
  const src = "/editor/audio?path=" + encodeURIComponent(st.path);
  if (player.dataset.path !== st.path) {
    if (!player.paused) player.pause();
    player.dataset.path = st.path; player.src = src; player.currentTime = 0; auditioned = {}; deskHad = false;
    renderTransport(); report();
  }
}
// touch: you did something (play, pause, a jump, a click on the ruler). A paused Edycja holds the lights only
// 20 s after your last move, so one left open never keeps them while you play in VirtualDJ.
async function report(touch = false) {
  if (!deskOn() || playlistPreview || document.visibilityState !== "visible") return;
  await fetch("/editor/transport", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path: st.path, t: player.currentTime || 0, playing: !player.paused && !player.ended, touch }) }).catch(() => null);
}
function release() {
  fetch("/editor/transport", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ release: true }), keepalive: true }).catch(() => null);
}
player.addEventListener("play", newTake);
for (const ev of ["play", "pause", "seeked", "loadedmetadata", "ended"]) player.addEventListener(ev, () => { report(true); renderTransport(); });
player.addEventListener("error", () => { if (deskOn()) flash("Przeglądarka nie odtworzy tego pliku (format albo brak pliku). Zagraj go w VirtualDJ."); });
setInterval(() => report(), 500);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible" && deskOn()) { saveFaders(); player.pause(); release(); }
  else report(true);
});
addEventListener("pagehide", release);
function renderTransport() {
  const playing = !player.paused && !player.ended;
  const icon = playing ? "M6 5h4.500v14H6zM13.500 5H18v14h-4.500z" : "M7 4.500v15l12-7.500z";
  $("tplay").querySelector("path").setAttribute("d", icon);
  $("tplay").setAttribute("aria-label", playing ? "Pauza" : "Graj");
  $("tplay").setAttribute("aria-pressed", String(playing));
  if (st) renderRecBig();
}
function togglePlay() {
  if (!deskOn()) return;
  if (player.paused) {
    if (live.onAir) return flash("VirtualDJ gra na głos: najpierw go zatrzymaj, potem graj w Edycji.");
    player.play().catch(e => flash(`Nie da się odtworzyć: ${e.message}`));
  } else player.pause();
}
function seekBar(bar) {
  if (!deskOn()) return;
  const sec = Math.max(0, barToSec(Math.min(st.bars + 1, bar)));   // down to 0:00, also before bar 1
  player.currentTime = sec;
  live.bar = barAt(sec);
  if (view && zoomed() && (live.bar < view.from || live.bar > view.to))   // ⏮ ⏪ ⏩ out of a zoomed view: follow
    setView(pan(view, live.bar - (view.from + view.to) / 2, st.bars));
  renderLive();
}
let startClick = 0;
$("tplay").onclick = () => { $("tplay").blur(); togglePlay(); };
$("tback").onclick = () => seekBar(Math.floor(live.bar) - 4);
$("tfwd").onclick = () => seekBar(Math.floor(live.bar) + 4);
$("tstart").onclick = () => {
  const now = Date.now(), sec = sectionAt(live.bar), again = now - startClick < 1000;
  const i = sec ? st.sections.indexOf(sec) : -1;
  startClick = now;
  if (i < 0 || (i === 0 && again)) return seekBar(-1e9);           // before the first section: to 0:00
  seekBar(again && i > 0 ? st.sections[i - 1].start_bar : sec.start_bar);
};
for (const b of $("source").children) b.onclick = () => {
  b.blur();
  if (b.dataset.source === source || !st) return;
  source = b.dataset.source;
  if (source === "vdj") { player.pause(); release(); auditioned = {}; fader.held = {}; }   // the open track stays
  load();
};

let lastMsg = null;
// The head preview from pozycje.html outranks the show and the keys; say so, and turn it off only on a click.
$("pwoff").onclick = async () => {
  $("pwoff").blur();
  const r = await fetch("/bank/preview", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ off: true }) }).catch(() => null);
  flash(!r ? "Brak połączenia z programem." : r.status === 403 ? "Najpierw zaloguj się kodem w panelu operatora." : r.ok ? "Podgląd głów wyłączony: głowy znów grają pokaz." : "Nie udało się wyłączyć podglądu.");
};
const stream = new EventSource("/live/stream");
let heard = 0, leads;                              // when the program last spoke; the track that leads in VirtualDJ
stream.onmessage = e => { lastMsg = e.data; heard = performance.now(); };
stream.onerror = () => { live.online = false; renderHeader(); };
setInterval(() => { if (heard && !simulated && live.online && performance.now() - heard > 2500) { live.online = false; renderHeader(); } }, 1000);
let shown = null;
requestAnimationFrame(function loop() {
  let fresh = false;
  if (lastMsg && lastMsg !== shown && !simulated) {
    fresh = true;
    const m = JSON.parse(lastMsg);
    if (director && director.path !== st?.path) $("director").close();
    if (m.vdj_on_air && demo) stopDemo();
    if (scene && m.dmx && !stillMode() && !director?.comparison && !playlistPreview && !demo) {
      stillShown = "";
      scene.apply(Uint8Array.from(atob(m.dmx), c => c.charCodeAt(0)));
      scene.home(m.home);
      scene.setLaserDark?.(m.visual?.laser_only === true);
    }
    if (!playlistPreview && !demo) scene?.setHaze(m.haze ?? null);
    if (!live.online) { live.online = true; renderHeader(); }
    const wasOnAir = live.onAir, hadDesk = !!live.desk;
    if (m.playing && !live.playing && !live.desk) newTake();        // VirtualDJ started playing
    if (leads !== undefined && leads !== (m.track?.name ?? null) && !held.size) load();     // another track leads: is it this one?
    leads = m.track?.name ?? null;
    live = { bar: barOf(m, st?.playing_here && !m.desk ? st : null), t: m.t, playing: !!m.playing, status: m.status, online: true, desk: m.desk, onAir: !!m.vdj_on_air, lamps: !!m.lines?.length };
    $("pwarn").hidden = !m.preview;
    if (deskOn() && live.onAir && !wasOnAir) {
      if (!player.paused) player.pause();
      flash("VirtualDJ gra: Edycja zatrzymała muzykę, światła słuchają VirtualDJ.", false);
    }
    if (live.desk) deskHad = true;
    if (live.onAir !== wasOnAir || !!live.desk !== hadDesk) { renderHeader(); if (!live.desk) showStill(); }
    shown = lastMsg;
  }
  if (deskHere()) {                                   // smooth playhead from our own player
    live.t = player.currentTime; live.bar = barAt(player.currentTime); live.playing = !player.paused;
  }
  if (fresh || deskHere()) renderLive();
  if (fresh) renderFog();
  review.tick();
  if (director?.motion) directorPlayer.tick($("directorloop").checked);
  if (demo) demoFrame(performance.now());
  tickFaders();
  scene?.render();
  requestAnimationFrame(loop);
});
setInterval(() => { if (st && document.visibilityState === "visible" && !held.size && !dragging && !document.querySelector("button:active")) load(); else renderHeader(); }, 3000);
addEventListener("resize", () => { if (st) { drawWaves(); renderBar(); } });
addEventListener("keyup", e => { if (e.key === "Alt") e.preventDefault(); });      // Alt+click cuts: never the browser's menu
await load();
if (st && !st.vdj) {                              // no VirtualDJ in the settings: Edycja plays the music
  path = st.path; source = "desk"; await load();
  const b = $("source").querySelector("[data-source=vdj]"); b.disabled = true; b.title = "VirtualDJ nie jest podłączony (ustawienia: virtualdj)";
}
askLeftovers();
window.__edytor = { state: () => st, post, load, setPath: p => { path = p; return load(); }, live: () => live, rec, render,
  openTrack, openLibrary, pickView, player, chosen, view: () => view, setView, stage: () => scene?.state(),
  // Pretend VirtualDJ plays this track at a given bar (stops the live stream; reload the page to undo).
  simulate: ({ bar, playing = true }) => {
    stream.close(); simulated = true; st.playing_here = true;
    live = { bar, t: barToSec(bar), playing, status: null, online: true };
    render();
  } };
