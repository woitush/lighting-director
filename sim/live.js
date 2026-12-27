// Live simulator: plays the track, tells the server where it is, draws the frames the server streams back
// (show + operator panel), i.e. exactly what would go to the lamps.
import { createScene } from "./scene.js";

const $ = id => document.getElementById(id);
const audio = $("audio");
const UNVERIFIED = { assign: "które lampy stoją gdzie", head: "ruch i kolory głów", cob: "kanały COB-ów" };
const NAMES = { strobe: "strobo", fog: "dym", flash: "błysk", blackout: "blackout" };
let scene = null;

function showError(text) {
  $("err").firstElementChild.textContent = text; $("err").style.display = text ? "block" : "none";
}
const audioMissing = () => showError("Nie udało się wczytać dźwięku utworu (czy dysk z muzyką jest podłączony?).");
audio.addEventListener("error", audioMissing);
if (audio.error || audio.networkState === HTMLMediaElement.NETWORK_NO_SOURCE) audioMissing();
if (typeof THREE === "undefined") showError("Nie wczytała się biblioteka 3D (brak internetu?).");

const get = async path => { const r = await fetch(path); if (!r.ok) throw new Error(`${path}: ${r.status}`); return r.json(); };
const [info, rig] = await Promise.all([get("/live/info"), get("/live/rig.json")])
  .catch(e => { showError(`Brak połączenia z programem: ${e.message}`); throw e; });

$("code").textContent = info.code || "····";
$("urls").innerHTML = info.lan && info.panel_urls.length
  ? "W sieci: " + info.panel_urls.map(u => `<a href="${u}" target="_blank">${u.replace(/^http:\/\//, "")}</a>`).join(" · ")
  : "Panel działa tylko na tym komputerze (uruchom z --lan, żeby otworzyć go z telefonu).";
const warnings = [];
if (info.unverified.length) warnings.push("Kalibracja niepotwierdzona: " + info.unverified.map(k => UNVERIFIED[k] || k).join(", ") + ".");
const off = [["strobe", "stroboskop"], ["lasers", "lasery"], ["fog", "dym"]].filter(([k]) => !info.allow[k]).map(([, name]) => name);
if (off.length) warnings.push(`Wyłączone w ustawieniach: ${off.join(", ")}.`);
if (warnings.length) { $("warn").textContent = warnings.join(" "); $("warn").style.display = "block"; }

scene = createScene(rig, $("view"));
function resize() {
  const h = $("nav").offsetHeight;
  document.documentElement.style.setProperty("--navh", h + "px");
  if (scene) scene.resize(h);
}
addEventListener("resize", resize);
resize();

// ---- tell the server where the track is (unless VirtualDJ does) ----
const vdj = info.source === "vdj";
if (vdj) {
  audio.removeEventListener("error", audioMissing);
  audio.removeAttribute("src"); audio.load();
  showError("");
} else {
  $("transport").hidden = false; document.body.classList.add("local");
  const report = () => fetch("/live/transport", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ t: audio.currentTime, playing: !audio.paused && !audio.ended && audio.readyState >= 3 }) }).catch(() => {});
  for (const ev of ["play", "playing", "pause", "waiting", "seeked", "ended", "loadedmetadata"]) audio.addEventListener(ev, report);
  setInterval(() => { if (!audio.paused) report(); }, 1000);
  report();
}

const secondsAt = bar => info.first_beat + (bar - 1) * 240 / info.bpm;
const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
$("seek").max = info.length_s;
$("play").onclick = () => {
  if (audio.paused) audio.play().catch(e => audio.error ? audioMissing() : showError(`Odtwarzanie zablokowane: ${e.message}`));
  else audio.pause();
};
audio.addEventListener("play", () => $("play").textContent = "Pauza");
audio.addEventListener("pause", () => $("play").textContent = "Odtwórz");
$("seek").oninput = e => { audio.currentTime = +e.target.value; };
$("seek").onchange = e => e.target.blur();
const jump = () => { const b = +$("jump").value; if (b >= 1) audio.currentTime = Math.max(0, secondsAt(b)); };
$("go").onclick = jump;
$("jump").addEventListener("keydown", e => { if (e.key === "Enter") jump(); });

// ---- frames from the server ----
let last = null;
const stream = new EventSource("/live/stream");
stream.onmessage = e => { last = JSON.parse(e.data); };
stream.onerror = () => { $("tname").textContent = "Brak połączenia z programem…"; };

function chips(status, autoloop) {
  const out = [];
  for (const [name, h] of Object.entries(status.holds)) {
    if (h.on) out.push(`<span class="chip hot">${NAMES[name]}</span>`);
    else if (h.pause_s > 0) out.push(`<span class="chip">${NAMES[name]}: przerwa ${Math.ceil(h.pause_s)} s</span>`);
  }
  if (autoloop && autoloop.on) out.push(`<span class="chip on">autoloop: ${autoloop.name}</span>`);
  if (status.palette) out.push(`<span class="chip on">kolory: ${status.palette}</span>`);
  if (status.heads) out.push(`<span class="chip on">głowy: ${status.heads}</span>`);
  if (status.uv) out.push(`<span class="chip on">UV</span>`);
  if (status.master < 1) out.push(`<span class="chip on">jasność ${Math.round(status.master * 100)}%</span>`);
  return out.join("");
}

const SECTION = { intro: "Intro", groove: "Groove", build: "Build", drop: "DROP", break: "Przerwa", outro: "Outro" };
const bare = name => name.replace(/\.(mp3|wav|aiff?|flac|m4a|mp4)$/i, "");
const set = (id, text) => { if ($(id).textContent !== text) $(id).textContent = text; };
const setHtml = (id, html) => { if ($(id).innerHTML !== html) $(id).innerHTML = html; };
const beatDots = bar => {
  const beat = bar >= 1 ? Math.floor(((bar - 1) % 1) * 4) : -1;
  return `<span id="beats" aria-hidden="true">${[0, 1, 2, 3].map(i => `<i class="${i === beat ? "on" : ""}"></i>`).join("")}</span>`;
};
let shown = null;
function frame() {
  if (last && last !== shown) {
    shown = last;
    const bin = atob(last.dmx), dmx = new Uint8Array(512);
    for (let i = 0; i < 512; i++) dmx[i] = bin.charCodeAt(i);
    scene.apply(dmx); scene.home(last.home); scene.setHaze(last.haze ?? null);
    const at = vdj ? last.t : audio.currentTime;
    const paused = vdj ? !last.playing : audio.paused;
    const tr = last.track;
    const free = tr && !tr.show;                         // another VirtualDJ track: its own beat
    const bar = free ? last.looks_bar : last.bar;
    set("tname", tr ? bare(tr.name) : bare(info.audio || "Pokaz"));
    const parts = [];
    if (vdj) parts.push(`<span class="src">VirtualDJ</span>`);
    const bpm = (+(tr ? tr.bpm : info.bpm)).toFixed(1).replace(/\.0$/, "");
    parts.push(`<span><b>${bpm}</b> BPM</span>`);
    parts.push(`<span>takt <b>${bar < 1 ? "–" : Math.floor(bar)}</b> ${beatDots(bar)}</span>`);
    parts.push(`<span><b>${clock(at)}</b>${free ? "" : " / " + clock(info.length_s)}</span>`);
    if (paused) parts.push(`<span>pauza</span>`);
    if (free && tr.generated) parts.push(`<span>pokaz ${tr.style}</span>`);
    if (free && !tr.grid) parts.push(`<span>brak siatki rytmu w bazie VirtualDJ</span>`);
    setHtml("tmeta", parts.join(""));
    const sec = free && tr.section;
    $("section").style.display = sec ? "inline-block" : "none";
    if (sec) { set("section", SECTION[sec] || sec); $("section").className = "k-" + sec; $("section").style.background = `var(--${sec})`; }
    if (!vdj && document.activeElement !== $("seek")) $("seek").value = audio.currentTime;
    const note = last.note || "";
    if ($("err").dataset.note !== note) { $("err").dataset.note = note; showError(note); }
    setHtml("chips", chips(last.status, last.autoloop));
  }
  scene.render(); requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
window.__live = { audio, secondsAt, state: () => scene.state(), haze: () => scene.haze(), last: () => last, lookFrom: (a, b) => scene.lookFrom(a, b) };
