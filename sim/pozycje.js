// Head positions and motions: pick one per row, the server moves the heads (simulator, and lamps with --lamps).
import { createScene } from "./scene.js";

const $ = id => document.getElementById(id);
const ROWS = {                                        // the same words as in Edycja
  position: [["center", "Środek parkietu"], ["dj", "Na DJ-a"], ["crossed", "Na krzyż"], ["up", "W górę"], ["down", "W dół"],
             ["fan", "Wachlarz"], ["decenter", "Na zewnątrz"], ["left", "W lewo"], ["right", "W prawo"]],
  motion: [["stop", "Stoją"], ["circle", "Koło"], ["eight", "Ósemka"], ["pan", "Na boki"], ["tilt", "Góra–dół"], ["wave", "Fala od 1 do 4"]],
  cycle: [[4, "4 takty"], [2, "2 takty"], [1, "1 takt"], [0.5, "pół taktu"], [0.25, "ćwierć taktu"]],
  phase: [["together", "razem"], ["mirror", "w lustrze"], ["alternate", "na zmianę"], ["wave", "falą"]],
  size: [["small", "mały"], ["medium", "średni"], ["large", "duży"]],
};
const STEP = [[false, "płynnie"], [true, "skokami"]];
const clockText = (bar, m, extra = "") => `${m.playing ? "W rytm muzyki" : "Muzyka nie gra, liczy zegar programu"}${bar >= 1 ? `, takt ${Math.floor(bar)}` : ""}${extra}`;
let spec = { position: "center", motion: "stop", cycle: 1, step: false, phase: "together", size: "medium" };
let active = false;

function flash(text) { $("msg").textContent = text; $("msg").style.display = text ? "block" : "none"; }

function label(key, value) { return (key === "step" ? STEP : ROWS[key]).find(([v]) => v === value)?.[1] ?? value; }

function paint() {
  for (const button of document.querySelectorAll(".opt"))
    button.setAttribute("aria-pressed", String(active && spec[button.dataset.key] === JSON.parse(button.dataset.value)));
  const moving = active && spec.motion !== "stop";
  for (const b of document.querySelectorAll(".needs-motion .opt")) { b.disabled = !moving; b.title = moving ? "" : "Najpierw wybierz ruch"; }
  $("rows").classList.toggle("still", !moving);              // tempo, spread and size say nothing about heads that stand
  $("combo").classList.toggle("idle", !active); $("back").disabled = !active;
  const low = (k) => label(k, spec[k]).toLowerCase();
  $("combo").textContent = active ? [label("position", spec.position), spec.motion !== "stop" && low("motion")].filter(Boolean).join(", ") : "Podgląd wyłączony";
  $("combotext").textContent = !active ? "Głowy słuchają pokazu. Kliknij pozycję na dole, żeby ją obejrzeć."
    : `${moving ? `Jeden ruch trwa ${low("cycle")}, ${low("step")}; ${low("phase")}, zasięg ${low("size")}. ` : "Głowy stoją. "}To zastępuje pokaz także po wyjściu z tej strony. Przed graniem kliknij „Wróć do pokazu”.`;
}

let asked = -1e9;                        // when this page last changed something: a frame on its way still shows the old state
async function send(body) {
  asked = performance.now(); told = "?";
  const r = await fetch("/bank/preview", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
    .catch(() => null);
  if (!r) return flash("Brak połączenia z programem.");
  if (r.status === 403) return flash("Najpierw zaloguj się kodem w panelu operatora, potem wróć tutaj.");
  if (!r.ok) return flash((await r.json()).error || "Nie przyjęto.");
  flash("");
}

function choose(key, value) { spec[key] = value; active = true; paint(); send(spec); }

for (const [key, options] of Object.entries(ROWS)) {
  const box = document.querySelector(`#r-${key} .opts`);
  const add = (k, [value, text]) => {
    const b = document.createElement("button");
    b.className = "opt"; b.textContent = text; b.dataset.key = k; b.dataset.value = JSON.stringify(value);
    b.onclick = () => choose(k, value);
    box.appendChild(b);
  };
  options.forEach(o => add(key, o));
  if (key === "cycle") { box.appendChild(Object.assign(document.createElement("span"), { className: "sep" })); STEP.forEach(o => add("step", o)); }
}
$("back").onclick = () => { active = false; paint(); send({ off: true }); };
paint();

const rig = await fetch("/live/rig.json").then(r => r.json()).catch(() => null);
if (!rig || typeof THREE === "undefined") flash("Nie wczytał się podgląd 3D (brak programu albo internetu).");
const scene = rig && typeof THREE !== "undefined" ? createScene(rig, $("view"), "wide") : null;
if (scene) {
  const fit = () => scene.resize();
  addEventListener("resize", fit); fit();
  requestAnimationFrame(function loop() { scene.render(); requestAnimationFrame(loop); });
}

let told = "null";                       // the preview the program last reported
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
  // The program's word counts: the preview may be switched on or off elsewhere (Występ, another computer).
  if (performance.now() - asked > 700 && JSON.stringify(m.preview || null) !== told) {
    told = JSON.stringify(m.preview || null); active = !!m.preview; if (m.preview) spec = { ...spec, ...m.preview }; paint();
  }
  if (scene && m.dmx) {
    const bin = atob(m.dmx), dmx = new Uint8Array(512);
    for (let i = 0; i < 512; i++) dmx[i] = bin.charCodeAt(i);
    scene.apply(dmx); scene.home(m.home); scene.setHaze(m.haze ?? null);
  }
  const bar = m.preview ? m.preview_bar : m.playing ? m.looks_bar : 0;     // looks_bar: the beat of the track that plays
  $("clocktext").textContent = m.preview ? clockText(bar, m) : m.playing ? clockText(bar, m) : "Muzyka nie gra";
  const phase = bar >= 1 ? ((bar - 1) * 4) % 1 : 1;
  $("beat").style.opacity = (0.15 + 0.85 * Math.max(0, 1 - phase * 3)).toFixed(2);
};
window.__pozycje = { spec: () => spec, choose };
