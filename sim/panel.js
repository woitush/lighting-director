// Operator panel: live view of the room on top, desk below. The server enforces every limit; this page only asks.
import { createScene } from "./scene.js";
import { holding, stillLit, backToShow } from "./commands.js";

const $ = id => document.getElementById(id);
const HOLD_PL = { strobe: "strobo", fog: "dym", flash: "błysk", blackout: "blackout" };
const SVG = "http://www.w3.org/2000/svg";

async function post(path, body = {}) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(() => null);
  if (!r) { if (started) say("Brak połączenia z programem."); return { error: "Brak połączenia z programem." }; }
  const data = await r.json().catch(() => ({}));
  if (r.status === 403 && path !== "/panel/login") showLogin();
  return { status: r.status, ...data };
}

let msgTimer = null;
function say(text) {
  $("msg").textContent = text;
  $("msg").classList.add("show");
  clearTimeout(msgTimer);
  msgTimer = setTimeout(() => $("msg").classList.remove("show"), 2600);
}
function showLogin() { $("main").classList.add("hidden"); $("login").classList.remove("hidden"); $("code").focus(); }

async function login() {
  const r = await post("/panel/login", { code: $("code").value.trim() });
  if (r.ok) start();
  else $("loginmsg").textContent = r.error === "zły kod albo chwilowa blokada" ? "Zły kod albo za dużo prób — odczekaj chwilę." : (r.error || "Zły kod.");
}
$("enter").onclick = login;
$("code").addEventListener("keydown", e => { if (e.key === "Enter") login(); });

let info = null, rig = null, scene = null, status = null, started = false;

async function start() {
  if (started) return;
  started = true;
  $("login").classList.add("hidden");
  $("main").classList.remove("hidden");
  [info, rig] = await Promise.all([fetch("/live/info").then(r => r.json()), fetch("/live/rig.json").then(r => r.json())]);
  $("track").textContent = info.audio.replace(/\.(mp3|wav|flac|m4a|aiff?|ogg)$/i, "");
  buildPalettes();
  buildRoom();
  if (typeof THREE !== "undefined") {
    scene = createScene(rig, $("view"));
    const fit = () => scene.resize();
    addEventListener("resize", fit);
    fit();
    requestAnimationFrame(function loop() { scene.render(); requestAnimationFrame(loop); });
  } else {
    $("view").textContent = "";
    say("Podgląd 3D niedostępny (brak internetu) — przyciski działają.");
  }
  connect();
}

// ---- hold pads ----
for (const button of document.querySelectorAll(".hold")) {
  const name = button.dataset.name;
  const { start, stop } = holding(what => post(`/panel/${what}`, { name }), {
    refused: r => { if (r.status) say(`${button.querySelector("b").textContent}: ${r.reason || r.error || "nie teraz"}`); } });
  button.addEventListener("pointerdown", e => { e.preventDefault(); button.setPointerCapture(e.pointerId); start(); });
  for (const ev of ["pointerup", "pointercancel", "lostpointercapture"]) button.addEventListener(ev, stop);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState !== "visible") stop(); });
  button.addEventListener("contextmenu", e => e.preventDefault());
}

// ---- colours: each palette drawn as its six PAR lamps ----
function buildPalettes() {
  const box = $("palettes");
  const add = (name, colors) => {
    const b = document.createElement("button");
    b.className = "pal" + (name ? "" : " show");
    b.dataset.palette = name ?? "";
    const lamps = (colors || Array(6).fill("transparent")).map(c => `<i style="--c:${c}"></i>`).join("");
    b.innerHTML = `<div class="lamps">${lamps}</div><span>${name ?? "Kolory z pokazu"}</span>`;
    b.onclick = () => post("/panel/set", { palette: name });
    box.appendChild(b);
  };
  add(null, null);
  for (const [name, p] of Object.entries(info.palettes)) add(name, p.par_colors);
}

// ---- room plan: click where the heads should point ----
const TARGET_LABEL = { console: "Konsola", centre: "Środek", left: "Lewo", right: "Prawo" };
let roomTargets = {}, beams = null;

function buildRoom() {
  const r = rig.room, W = r.room.width_m * 100, D = r.room.depth_m * 100, zone = r.crowd_zone;
  const svg = $("room");
  svg.setAttribute("viewBox", `-40 -40 ${W + 80} ${D + 80}`);
  const el = (tag, attrs, parent = svg) => {
    const e = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    parent.appendChild(e);
    return e;
  };
  el("rect", { x: 0, y: 0, width: W, height: D, class: "wall" });
  el("rect", { x: zone.x1 * 100, y: zone.y1 * 100, width: (zone.x2 - zone.x1) * 100, height: (zone.y2 - zone.y1) * 100, class: "crowd" });
  const dj = r.dj_console;
  el("rect", { x: dj.x * 100 - 50, y: dj.y * 100 - 30, width: 110, height: 60, rx: 6, class: "console" });
  beams = el("g", {});
  const cx = (zone.x1 + zone.x2) / 2, cy = (zone.y1 + zone.y2) / 2;
  const points = {
    console: [dj.x, dj.y], centre: [cx, cy],
    left: [zone.x1 + (zone.x2 - zone.x1) / 4, cy], right: [zone.x1 + 3 * (zone.x2 - zone.x1) / 4, cy],
  };
  for (const [key, [x, y]] of Object.entries(points)) {
    const g = el("g", { class: "target", tabindex: 0, role: "button", "aria-label": TARGET_LABEL[key] });
    el("circle", { cx: x * 100, cy: y * 100, r: 30 }, g);
    el("text", { x: x * 100, y: y * 100 + 66 }, g).textContent = TARGET_LABEL[key];
    const pick = () => post("/panel/set", { heads: status && status.heads === key ? null : key });
    g.addEventListener("click", pick);
    g.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
    roomTargets[key] = { g, x: x * 100, y: y * 100 };
  }
  for (const f of rig.fixtures.filter(f => f.kind === "head")) {
    el("circle", { cx: f.pos[0] * 100, cy: f.pos[1] * 100, r: 13, class: "head" });
  }
  const chips = $("headchips");
  for (const [key, label] of [[null, "Głowy z pokazu"], ["up", "W górę"]]) {
    const b = document.createElement("button");
    b.className = "chip"; b.dataset.heads = key ?? "";
    b.textContent = label;
    b.onclick = () => post("/panel/set", { heads: key });
    chips.appendChild(b);
  }
}

function drawBeams(target) {
  beams.innerHTML = "";
  const t = roomTargets[target];
  if (!t) return;
  for (const f of rig.fixtures.filter(f => f.kind === "head")) {
    const line = document.createElementNS(SVG, "line");
    line.setAttribute("x1", f.pos[0] * 100); line.setAttribute("y1", f.pos[1] * 100);
    line.setAttribute("x2", t.x); line.setAttribute("y2", t.y); line.setAttribute("class", "beam");
    beams.appendChild(line);
  }
}

$("uv").onclick = () => post("/panel/set", { uv: !(status && status.uv) });
let masterTimer = null;
$("master").oninput = e => {
  $("masterv").textContent = `${e.target.value}%`;
  clearTimeout(masterTimer);
  masterTimer = setTimeout(() => post("/panel/set", { master: e.target.value / 100 }), 60);
};
let looks = null;
$("program").onclick = async () => { const r = await post("/panel/reset"); if (r.ok) say(backToShow(stillLit(status, looks, HOLD_PL))); else if (r.status) say(r.error || "Nie udało się wrócić do pokazu."); };

// ---- live frames and status ----
function connect() {
  const stream = new EventSource("/live/stream");
  stream.onopen = () => { $("conn").classList.add("ok"); $("conn").textContent = "połączono"; };
  stream.onerror = () => { $("conn").classList.remove("ok"); $("conn").textContent = "brak połączenia"; };
  let lastStatus = 0;
  stream.onmessage = e => {
    const m = JSON.parse(e.data);
    if (scene && m.dmx) {
      const bin = atob(m.dmx), dmx = new Uint8Array(512);
      for (let i = 0; i < 512; i++) dmx[i] = bin.charCodeAt(i);
      scene.apply(dmx); scene.home(m.home); scene.setHaze(m.haze ?? null);
    }
    const beatPhase = m.playing && m.looks_bar >= 1 ? ((m.looks_bar - 1) * 4) % 1 : 1;
    $("beat").style.opacity = (0.15 + 0.85 * Math.max(0, 1 - beatPhase * 3)).toFixed(2);
    const now = performance.now();
    if (now - lastStatus > 100) { lastStatus = now; status = m.status; looks = m.looks; render(m); }
  };
}

const pauseStart = {};
function render(m) {
  $("bar").textContent = !m.playing ? "pauza" : m.looks_bar < 1 ? "start" : `takt ${Math.floor(m.looks_bar)}`;
  for (const [name, h] of Object.entries(status.holds)) {
    const b = $(`h-${name}`); if (!b) continue;       // UV and the lasers: Występ has buttons for them
    const meter = b.querySelector(".meter");
    b.classList.toggle("on", h.on);
    b.classList.toggle("wait", !h.on && h.pause_s > 0);
    let note = "", fill = 0;
    if (h.on && h.left_s == null) fill = 1;
    else if (h.on) {
      note = `jeszcze ${Math.max(0, h.left_s).toFixed(0)} s`;
      fill = Math.max(0, h.left_s) / h.max_s;
      delete pauseStart[name];
    } else if (h.pause_s > 0) {
      pauseStart[name] = Math.max(pauseStart[name] || 0, h.pause_s);
      note = `znowu za ${Math.ceil(h.pause_s)} s`;
      fill = 1 - h.pause_s / pauseStart[name];
    } else {
      delete pauseStart[name];
      if (name in info.allow && !info.allow[name]) note = "wyłączone w ustawieniach";
    }
    meter.style.width = `${(fill * 100).toFixed(1)}%`;
    b.querySelector("small").textContent = note;
  }
  for (const b of document.querySelectorAll(".pal")) b.classList.toggle("sel", (b.dataset.palette || null) === status.palette);
  for (const [key, t] of Object.entries(roomTargets)) t.g.classList.toggle("sel", status.heads === key);
  for (const b of document.querySelectorAll(".chip")) b.classList.toggle("sel", (b.dataset.heads || null) === status.heads);
  drawBeams(status.heads);
  $("uv").classList.toggle("sel", status.uv);
  $("uv").setAttribute("aria-pressed", String(status.uv));
  if (document.activeElement !== $("master")) {
    $("master").value = Math.round(status.master * 100);
    $("masterv").textContent = `${$("master").value}%`;
  }
}

// Logged in already (or on the DJ computer)? An empty change is a harmless check.
post("/panel/set", {}).then(r => { if (r.ok) start(); else showLogin(); });
