// Autoloops: 4 banks × 8 looping light programs; the server plays one and moves on every 16 bars.
import { createScene } from "./scene.js";

const $ = id => document.getElementById(id);
const BANKS = [["dynamic", "Dynamic"], ["upbeat", "Upbeat"], ["smooth", "Smooth"], ["random", "Random"]];
const PARS = { static: "stałe", pulse: "puls na bit", pulse13: "puls 1 i 3", chase: "przebieg", pingpong: "ping-pong",
               alternate: "na zmianę", sparkle: "migotanie", breathe: "oddech" };
// the same words as in Edycja
const POS = { center: "środek parkietu", dj: "na DJ-a", crossed: "na krzyż", up: "w górę", down: "w dół", fan: "wachlarz", decenter: "na zewnątrz", left: "w lewo", right: "w prawo" };
const MOT = { stop: "", circle: "koło", eight: "ósemka", pan: "na boki", tilt: "góra–dół", wave: "fala" };
const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const clockText = (bar, m, extra = "") => `${m.playing ? "W rytm muzyki" : "Muzyka nie gra, liczy zegar programu"}${bar >= 1 ? `, takt ${Math.floor(bar)}` : ""}${extra}`;
const takty = n => n === 1 ? "takt" : (n % 10 >= 2 && n % 10 <= 4 && !(n % 100 >= 12 && n % 100 <= 14)) ? "takty" : "taktów";
let palettes = {};
let banks = null, state = null;

function flash(text) {
  $("msg").textContent = text; $("msg").style.display = text ? "block" : "none";
  clearTimeout(flash.t); if (text) flash.t = setTimeout(() => flash(""), 3500);
}
async function post(path, body = {}) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(() => null);
  if (!r) return flash("Brak połączenia z programem.");
  if (r.status === 403) return flash("Najpierw zaloguj się kodem w panelu operatora.");
  const data = await r.json().catch(() => ({}));
  if (!r.ok || data.ok === false) flash(data.error || "Nie przyjęto.");
}

function describe(loop) {
  const h = loop.heads;
  return [`PAR-y: ${PARS[loop.pars]}`, `głowy: ${[POS[h.position], MOT[h.motion]].filter(Boolean).join(", ")}`, loop.cob !== "off" && "COB", loop.strobe !== "off" && "strobo"].filter(Boolean).join("; ");
}
const swatches = loop => [loop.palette, loop.palette_b].filter(Boolean).map(name => palettes[name] ? `<span class="sw" title="${esc(name)}">${[...new Set(palettes[name].par_colors)].slice(0, 3).map(c => `<i style="background:${esc(c)}"></i>`).join("")}</span>` : "").join("");

function renderBanks() {
  $("banks").innerHTML = "";
  for (const [key, label] of BANKS) {
    const col = document.createElement("section");
    col.className = "bank"; col.setAttribute("aria-label", `Bank ${label}`);
    col.innerHTML = `<h2>${label}</h2><div class="loops"></div>`;
    (banks[key] || []).forEach((loop, index) => {
      if (!loop) return;
      const b = document.createElement("button");
      b.className = "loop"; b.dataset.bank = key; b.dataset.index = index;
      b.innerHTML = `<b>${esc(loop.name)}<em class="sws">${swatches(loop)}</em></b><span>${esc(describe(loop))}</span>`;
      b.title = `Kolory: ${[loop.palette, loop.palette_b].filter(Boolean).join(" i ")}. ${describe(loop)}`;
      b.onclick = () => post("/autoloops/play", { bank: key, index });
      col.querySelector(".loops").appendChild(b);
    });
    $("banks").appendChild(col);
  }
}

let painted = "";
function paint(a) {
  $("phrase").style.width = a.on ? `${(1 - a.bars_left / 16) * 100}%` : "0";
  const left = a.on ? Math.max(1, Math.ceil(a.bars_left)) : 0, key = JSON.stringify([a.on, a.bank, a.index, a.name, a.repeat, a.mode, a.scope, left]);
  if (key === painted) return;
  painted = key;
  const press = (b, on) => b.setAttribute("aria-pressed", String(!!on));
  for (const b of document.querySelectorAll(".loop")) press(b, a.on && b.dataset.bank === a.bank && +b.dataset.index === a.index);
  press($("repeat"), a.repeat);
  for (const b of document.querySelectorAll("[data-mode]")) press(b, b.dataset.mode === a.mode);
  for (const b of document.querySelectorAll("[data-scope]")) press(b, b.dataset.scope === a.scope);
  const label = (BANKS.find(([k]) => k === a.bank) || [, ""])[1];
  $("stop").disabled = !a.on; $("now").classList.toggle("idle", !a.on);
  $("now").textContent = a.on ? a.name : "Gra pokaz, autoloopy są wyłączone";
  $("nowtext").textContent = !a.on ? "Kliknij autoloop na dole, żeby zastąpił automat. Po 16 taktach sam przejdzie do następnego."
    : `Bank ${label}, ${a.index + 1} z 8. ${a.repeat ? `Za ${left} ${takty(left)} zacznie się od nowa.` : `Następny za ${left} ${takty(left)}.`}`;
}

$("prev").onclick = () => post("/autoloops/prev");
$("next").onclick = () => post("/autoloops/next");
$("repeat").onclick = () => post("/autoloops/repeat", { on: !(state && state.repeat) });
$("stop").onclick = () => post("/autoloops/stop");
for (const b of document.querySelectorAll("[data-mode]")) b.onclick = () => post("/autoloops/mode", { mode: b.dataset.mode });
for (const b of document.querySelectorAll("[data-scope]")) b.onclick = () => post("/autoloops/mode", { scope: b.dataset.scope });

const [bankData, rig, info] = await Promise.all([
  fetch("/autoloops/bank").then(r => r.ok ? r.json() : Promise.reject(r.status)),
  fetch("/live/rig.json").then(r => r.json()),
  fetch("/live/info").then(r => r.ok ? r.json() : {}).catch(() => ({})),
]).catch(e => { flash(e === 403 ? "Najpierw zaloguj się kodem w panelu operatora." : "Brak połączenia z programem."); throw e; });
banks = bankData.banks; palettes = info.palettes || {};
renderBanks();

const scene = typeof THREE !== "undefined" ? createScene(rig, $("view"), "wide") : null;
if (!scene) flash("Nie wczytał się podgląd 3D (brak internetu?).");
else {
  const fit = () => scene.resize();
  addEventListener("resize", fit); fit();
  requestAnimationFrame(function loop() { scene.render(); requestAnimationFrame(loop); });
}

const stream = new EventSource("/live/stream");
function connection(ok) { $("conn").className = "conn " + (ok ? "on" : "bad"); $("conn").querySelector("span").textContent = ok ? "Połączono z programem" : "Brak połączenia z programem"; if (!ok) $("clocktext").textContent = "Scena stoi: brak połączenia"; }
let heard = 0;                          // when the program last spoke: an open line that went quiet is no connection either
setInterval(() => { if (heard && performance.now() - heard > 2500) connection(false); }, 1000);
stream.onopen = () => connection(true);
stream.onerror = () => connection(false);
stream.onmessage = e => {
  if (!heard || performance.now() - heard > 2500) connection(true);
  heard = performance.now();
  const m = JSON.parse(e.data);
  if (scene && m.dmx) {
    const bin = atob(m.dmx), dmx = new Uint8Array(512);
    for (let i = 0; i < 512; i++) dmx[i] = bin.charCodeAt(i);
    scene.apply(dmx); scene.home(m.home); scene.setHaze(m.haze ?? null);
  }
  if (m.autoloop) { state = m.autoloop; paint(state); }
  const bar = m.looks_bar;
  const tr = m.track && m.playing ? `, ${m.track.name.replace(/\.[a-z0-9]{2,5}$/i, "")}${m.track.grid ? "" : " (bez siatki rytmu)"}` : "";
  $("clocktext").textContent = clockText(bar, m, tr);
  const phase = bar >= 1 ? ((bar - 1) * 4) % 1 : 1;
  $("beat").style.opacity = (0.15 + 0.85 * Math.max(0, 1 - phase * 3)).toFixed(2);
};
window.__autoloopy = { post, state: () => state };
