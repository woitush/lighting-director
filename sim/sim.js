// Recorded simulator: draws, for the current audio time, exactly the DMX frame the lamps would get.
import { decode } from "./decode.js";
import { createScene } from "./scene.js";

const $ = id => document.getElementById(id);
const UNVERIFIED = { assign: "które lampy stoją gdzie", head: "ruch i kolory głów", cob: "kanały COB-ów" };
const audio = $("audio");
let scene = null;

function showError(text) { $("err").textContent = text; $("err").style.display = "block"; resize(); }
const audioMissing = () => showError("Nie udało się wczytać dźwięku utworu (czy dysk z muzyką jest podłączony?).");
// The audio may have failed before this module ran (it loads while CDN scripts load).
audio.addEventListener("error", audioMissing);
if (audio.error || audio.networkState === HTMLMediaElement.NETWORK_NO_SOURCE) audioMissing();

if (typeof THREE === "undefined") showError("Nie wczytała się biblioteka 3D (brak internetu?). Symulator potrzebuje jej z sieci.");

async function load() {
  const get = async (path, kind) => {
    const r = await fetch(path);
    if (!r.ok) throw new Error(`${path}: ${r.status}`);
    return kind === "bin" ? new Uint8Array(await r.arrayBuffer()) : r.json();
  };
  return Promise.all([get("/data/meta.json"), get("/data/rig.json"), get("/data/frames.bin", "bin")]);
}

const [meta, rig, frames] = await load().catch(e => { showError(`Nie udało się wczytać pokazu: ${e.message}`); throw e; });

if (meta.unverified.length) {
  $("warn").textContent = "Kalibracja niepotwierdzona: " + meta.unverified.map(k => UNVERIFIED[k] || k).join(", ") +
    ". Symulator pokazuje ustawienia domyślne.";
  $("warn").style.display = "block";
}

scene = createScene(rig, $("view"));
function top() { return $("bar").offsetHeight + $("sections").offsetHeight + $("warn").offsetHeight + $("err").offsetHeight; }
function resize() { if (scene) scene.resize(top()); }
addEventListener("resize", resize);

const bars = t => 1 + (t - meta.first_beat) * meta.bpm / 240;
const secondsAt = bar => meta.first_beat + (bar - 1) * 240 / meta.bpm;
const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
$("seek").max = meta.length_s;
$("play").onclick = () => {
  if (audio.paused) audio.play().catch(e => showError(audio.error ? "Nie udało się wczytać dźwięku utworu (czy dysk z muzyką jest podłączony?)."
    : `Odtwarzanie zablokowane: ${e.message}`));
  else audio.pause();
};
audio.addEventListener("play", () => $("play").textContent = "Pauza");
audio.addEventListener("pause", () => $("play").textContent = "Odtwórz");
$("seek").oninput = e => { audio.currentTime = +e.target.value; };
$("seek").onchange = e => e.target.blur();
const jump = () => { const b = +$("jump").value; if (b >= 1) audio.currentTime = Math.max(0, secondsAt(b)); };
$("go").onclick = jump;
$("jump").addEventListener("keydown", e => { if (e.key === "Enter") jump(); });

const sectionButtons = meta.sections.map(s => {
  const b = document.createElement("button");
  b.textContent = `${Math.round(s.bar)} · ${s.label}`;
  b.onclick = () => { audio.currentTime = secondsAt(s.bar); };
  $("sections").appendChild(b);
  return [s.bar, b];
});
resize();

let lastIndex = -1;
function frame() {
  const t = audio.currentTime;
  const index = Math.min(meta.frames - 1, Math.max(0, Math.floor(t * meta.fps)));
  if (index !== lastIndex) {
    scene.apply(frames.subarray(index * 512, index * 512 + 512));
    lastIndex = index;
    const bar = bars(t);
    $("time").textContent = `takt ${bar < 1 ? "–" : bar.toFixed(2)} · ${clock(t)} / ${clock(meta.length_s)}`;
    if (document.activeElement !== $("seek")) $("seek").value = t;
    let current = null;
    for (const [start, b] of sectionButtons) { if (start <= bar) current = b; b.classList.remove("on"); }
    if (current) current.classList.add("on");
  }
  scene.render(); requestAnimationFrame(frame);
}
requestAnimationFrame(frame);
window.__sim = { audio, secondsAt, decode: () => decode(frames.subarray(lastIndex * 512, lastIndex * 512 + 512), rig) };
