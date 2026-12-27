// Static looks: 4 banks × 32 pads laid over the show. The server keeps the stack; this page shows and drives it.
import { createScene } from "./scene.js";
import { holding } from "./commands.js";

const $ = id => document.getElementById(id);
const KIND = { kolor: "kolor", ruch: "ruch", hit: "uderzenie", gobo: "gobo", strobo: "strobo", spot: "punkt", laser: "laser", dym: "dym", specjalne: "specjalny" };
const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
const clockText = (bar, m, extra = "") => `${m.playing ? "W rytm muzyki" : "Muzyka nie gra, liczy zegar programu"}${bar >= 1 ? `, takt ${Math.floor(bar)}` : ""}${extra}`;
let info = {}, banks = null, bank = "2", status = { active: [], pause: {} };

function flash(text) {
  $("msg").textContent = text; $("msg").style.display = text ? "block" : "none";
  clearTimeout(flash.t); if (text) flash.t = setTimeout(() => flash(""), 3500);
}

async function post(path, body = {}) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(() => null);
  if (!r) { flash("Brak połączenia z programem."); return null; }
  if (r.status === 403) { flash("Najpierw zaloguj się kodem w panelu operatora."); return null; }
  const data = await r.json().catch(() => ({}));
  if (!r.ok || data.ok === false) flash(data.error || "Nie przyjęto.");
  return data;
}

function colorsOf(look) {
  const part = (look.parts || []).find(p => p.set === "color");
  if (!part) return [];
  return [...new Set(Object.values(part.colors))].slice(0, 4);
}

function renderTabs() {
  $("tabs").innerHTML = "";
  for (const b of ["1", "2", "3", "4"]) {
    const count = banks[b].filter(Boolean).length;
    const t = document.createElement("button");
    t.className = "tab"; t.setAttribute("aria-pressed", String(b === bank));
    t.innerHTML = `Bank ${b}<span class="n">${count || "pusty"}</span>`;
    t.onclick = () => { letGo(); bank = b; renderTabs(); renderGrid(); };
    $("tabs").appendChild(t);
  }
}

// ---- pads ----
// What the settings file does not allow, and a laser without an approved look, stays off. Unknown counts as blocked.
const OFF = { dym: "fog", laser: "lasers", strobo: "strobe" }, off = look => OFF[look.group] && !info.allow?.[OFF[look.group]];
const blocked = look => off(look) || (look.group === "laser" ? look.parts.some(p => p.laser && !info.lasers_approved?.includes(p.laser)) : false);
const holds = new Map();      // "bank/slot" -> its hold: the release goes to the bank it was pressed in
function holdOf(slot) {
  const key = `${bank}/${slot}`, at = { bank, slot };
  if (!holds.has(key)) holds.set(key, holding(what => post(`/looks/${what}`, at)));     // post says why it was refused
  return holds.get(key);
}
const letGo = () => { for (const h of holds.values()) h.stop(); };
addEventListener("blur", letGo);
document.addEventListener("visibilitychange", () => { if (document.visibilityState !== "visible") letGo(); });

function renderGrid() {
  $("grid").innerHTML = "";
  banks[bank].forEach((look, slot) => {
    const pad = document.createElement("button");
    pad.dataset.slot = slot;
    if (!look) {
      pad.className = "pad empty"; pad.disabled = true; pad.setAttribute("aria-label", `Miejsce ${slot + 1}, puste`); pad.innerHTML = `<span class="num">${slot + 1}</span><span class="name"></span>`;
      $("grid").appendChild(pad); return;
    }
    const hold = look.mode === "hold";
    pad.className = "pad" + (hold ? " hold" : "") + (look.disabled ? " off" : "");
    pad.title = look.disabled || (hold ? "Przytrzymaj" : "Kliknij, żeby włączyć albo wyłączyć");
    const dots = colorsOf(look).map(c => `<i style="background:${esc(c)}"></i>`).join("");
    pad.innerHTML = `<span class="num">${slot + 1}</span><span class="name">${esc(look.name)}</span>` +
      (hold || !dots ? `<span class="kind">${KIND[look.group] || ""}${look.disabled ? ", niedostępne" : hold && !blocked(look) ? ", trzymaj" : ""}</span>` : "") + (dots ? `<span class="sw">${dots}</span>` : "") + (blocked(look) ? `<span class="tag">${off(look) ? "wyłączony w ustawieniach" : "zablokowany na lampach"}</span>` : "");
    if (blocked(look)) pad.title = off(look) ? (look.group === "strobo" ? "Zaświeci bez migania. Stroboskop włącza się w pliku ustawień." : "Włącza się go w pliku ustawień.") : "Zobaczysz go tylko na ekranie, prawdziwa lampa nie zadziała.";
    if (look.disabled) pad.setAttribute("aria-disabled", "true");
    if (look.disabled) pad.onclick = () => flash(`${look.name}: ${look.disabled}`);
    else if (hold) {
      const { start, stop } = holdOf(slot);
      pad.addEventListener("pointerdown", e => { pad.setPointerCapture(e.pointerId); start(); });
      for (const ev of ["pointerup", "pointercancel", "lostpointercapture", "blur"]) pad.addEventListener(ev, stop);
      pad.addEventListener("keydown", e => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); start(); } });
      pad.addEventListener("keyup", e => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); stop(); } });
    } else pad.onclick = () => post("/looks/toggle", { bank, slot });
    $("grid").appendChild(pad);
  });
  paintPads();
}

function paintPads() {
  const on = new Map(status.active.filter(a => a.bank === bank).map(a => [a.slot, a]));
  for (const pad of $("grid").children) {
    const a = on.get(+pad.dataset.slot);
    pad.classList.toggle("on", !!a && !a.hidden);
    pad.classList.toggle("hid", !!a && a.hidden);
    if (!pad.disabled) pad.setAttribute("aria-pressed", String(!!a && !a.hidden));
  }
}

function renderActive() {
  const box = $("active"); $("clear").disabled = !status.active.length;
  if (!status.active.length) { box.innerHTML = "<p>Nic nie jest włączone. Look nakłada się na pokaz, dopóki go nie wyłączysz.</p>"; return; }
  box.innerHTML = "";
  for (const a of status.active) {
    const row = document.createElement("div");
    row.className = "act" + (a.hidden ? " hidden" : "");
    row.innerHTML = `<b title="Bank ${a.bank}, miejsce ${a.slot + 1}">${esc(a.name)}</b><span class="left num">${a.left_s != null ? `jeszcze ${Math.ceil(a.left_s)} s` : a.hidden ? "nie świeci" : ""}</span>
      <button>${a.hidden ? "Przywróć" : "Zgaś na chwilę"}</button><button>Wyłącz</button>`;
    const [hide, off] = row.querySelectorAll("button"), look = banks[a.bank][a.slot];
    hide.setAttribute("aria-label", `${hide.textContent} ${a.name}`); off.setAttribute("aria-label", `Wyłącz ${a.name}`);
    hide.onclick = () => post("/looks/hide", { bank: a.bank, slot: a.slot, hidden: !a.hidden });
    off.onclick = () => post(look.mode === "hold" ? "/looks/release" : "/looks/toggle", { bank: a.bank, slot: a.slot });
    box.appendChild(row);
  }
}

$("light").onclick = () => post("/bank/backdrop", { on: true });
$("clear").onclick = () => post("/looks/clear");
for (const b of document.querySelectorAll("#backdrop button")) b.onclick = () => post("/bank/backdrop", { on: b.dataset.on === "1" });

// ---- start ----
const [bankData, rig, facts] = await Promise.all([
  fetch("/looks/bank").then(r => r.ok ? r.json() : Promise.reject(r.status)),
  fetch("/live/rig.json").then(r => r.json()),
  fetch("/live/info").then(r => r.ok ? r.json() : {}).catch(() => ({})),
]).catch(e => { flash(e === 403 ? "Najpierw zaloguj się kodem w panelu operatora." : "Brak połączenia z programem."); throw e; });
banks = bankData.banks; info = facts;
renderTabs(); renderGrid(); renderActive();

const scene = typeof THREE !== "undefined" ? createScene(rig, $("view"), "wide") : null;
if (!scene) flash("Nie wczytał się podgląd 3D (brak internetu?).");
else {
  const fit = () => scene.resize();
  addEventListener("resize", fit); fit();
  requestAnimationFrame(function loop() { scene.render(); requestAnimationFrame(loop); });
}

let shownActive = "";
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
  status = m.looks || status;
  const key = JSON.stringify(status.active);
  if (key !== shownActive) { shownActive = key; renderActive(); paintPads(); }
  for (const b of document.querySelectorAll("#backdrop button")) b.setAttribute("aria-pressed", String((b.dataset.on === "1") === !!m.backdrop));
  $("darkwhy").hidden = !status.active.length || m.playing || !!m.backdrop;
  const bar = m.looks_bar;
  const pause = Object.entries(status.pause || {}).map(([k, s]) => `, ${k === "strobe" ? "strobo" : "dym"} odpoczywa jeszcze ${Math.ceil(s)} s`).join("");
  $("clocktext").textContent = clockText(bar, m, pause);
  const phase = bar >= 1 ? ((bar - 1) * 4) % 1 : 1;
  $("beat").style.opacity = (0.15 + 0.85 * Math.max(0, 1 - phase * 3)).toFixed(2);
};
window.__looki = { post, bank: () => bank, status: () => status };
