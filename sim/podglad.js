import { frameStream, MODES, preview } from "./preview.js";
import { nowPlaying } from "./now-playing.js";
import { titleScroll } from "./title-scroll.js";
import { stageWave } from "./stage-wave.js?v=rolling";
import { titlePulse } from "./title-pulse.js";
import { visualBlack } from "./visuals.js";

const $ = id => document.getElementById(id);
const setAudienceTitle = titleScroll($("audience-title"));
const trackWave = stageWave($("audience-wave"));
const pulseTitle = titlePulse($("audience-pulse"));
const params = new URLSearchParams(location.search);
const selected = params.get("mode");
let mode = ["3d", "plan", "tv"].includes(selected) ? selected : "plan";
const token = /^[a-f\d]{16}$/.test(params.get("native") || "") ? params.get("native") : null;
const dj = params.get("quality") !== "full";
document.title = token ? `Lighting Director [${token}]` : `Lighting Director · ${MODES[mode]}`;

let rig, output, native = null, closed = false, timer;
let audience = mode === "tv", audienceActive = false, latestVisual, audienceAt = 0, audienceTick = 0;
const audienceButton = $("audience-toggle");
if (mode === "tv") {
  try { audience = localStorage.getItem("podglad-audience") !== "hidden"; } catch { /* use the default */ }
  audienceButton.hidden = false;
  audienceButton.setAttribute("aria-pressed", String(audience));
}
function setText(id, value) {
  if ($(id).textContent !== value) $(id).textContent = value;
}
function showAudience() {
  clearTimeout(audienceTick);
  const dark = audienceActive && visualBlack(latestVisual);
  document.documentElement.toggleAttribute("data-visual-dark", dark);
  const frame = audience && audienceActive && !dark
    ? nowPlaying(latestVisual, (performance.now() - audienceAt) / 1000) : null;
  $("audience").hidden = !frame;
  pulseTitle(latestVisual?.bar, Boolean(frame && latestVisual.audience.playing));
  if (!frame) { trackWave.clear(); return; }
  trackWave.push(latestVisual);
  setAudienceTitle(frame.title);
  setText("audience-other", frame.other);
  setText("audience-next", frame.next);
  setText("audience-remaining", frame.remaining);
  $("audience-mix").hidden = !frame.other;
  $("audience-next").hidden = !frame.next;
  $("audience-end").hidden = !frame.remaining;
  if (latestVisual.audience.playing && (frame.next || frame.remaining) && performance.now() - audienceAt < 1000) {
    audienceTick = setTimeout(showAudience, 250);
  }
}
function toggleAudience() {
  audience = !audience;
  audienceButton.setAttribute("aria-pressed", String(audience));
  try { localStorage.setItem("podglad-audience", audience ? "shown" : "hidden"); } catch { /* preference is optional */ }
  showAudience();
}
audienceButton.onclick = toggleAudience;
document.addEventListener("keydown", event => {
  if (mode === "tv" && event.code === "KeyI" && !event.repeat && !event.ctrlKey && !event.altKey && !event.metaKey) {
    event.preventDefault();
    toggleAudience();
  }
});
function message(text) {
  setText("message", text);
  $("message").hidden = !text;
}
const stream = frameStream(next => {
  if (output) { output.push(next); message(""); }
  if (mode === "tv") {
    latestVisual = next.visual;
    audienceAt = performance.now();
    showAudience();
  }
}, () => {
  latestVisual = null;
  showAudience();
  message("Łączenie z Lighting Director…");
});

function refresh() {
  const active = !closed && !!output && !document.hidden && (!token || native?.alive && !native.hidden);
  output?.active(active);
  stream.set(active ? mode === "tv" ? "status" : "full" : null);
  if (audienceActive !== Boolean(active && mode === "tv")) {
    audienceActive = Boolean(active && mode === "tv");
    if (!audienceActive) latestVisual = null;
    showAudience();
  }
}
function openPreview() {
  output = preview({ view: $("picture"), mode, rig, dj, onFps: n => {
    const fps = $("fps"), text = `${n} FPS`;
    if (fps.textContent !== text) fps.textContent = text;
  }, onError: () => {
    if (mode === "3d") {
      output?.stop();
      mode = "plan";
      message("Nie udało się uruchomić 3D. Włączam plan 2D.");
      openPreview();
    } else {
      message("Nie udało się włączyć podglądu.");
      closePreview();
    }
  } });
  refresh();
}
function closePreview() {
  closed = true;
  clearTimeout(timer);
  stream.set(null);
  output?.stop();
  output = null;
  audienceActive = false;
  showAudience();
}
async function poll() {
  const state = await fetch(`/live/preview/window?id=${token}`).then(r => r.ok ? r.json() : null).catch(() => null);
  if (closed) return;
  if (!state && !native?.alive) message("Czekam na okno Windows…");
  if (state) {
    native = state;
    $("pin").disabled = !state.alive;
    $("pin").setAttribute("aria-pressed", String(!!state.pinned));
    if (!state.alive && !state.opening) {
      closePreview();
      message("Okno podglądu zostało zamknięte.");
      return;
    }
  }
  refresh();
  timer = setTimeout(poll, 750);
}
if (token) {
  $("pin").hidden = false;
  $("pin").disabled = true;
  $("pin").onclick = async () => {
    const data = await fetch("/live/preview/top", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: token, on: !native?.pinned }) })
      .then(r => r.json()).catch(() => null);
    if (closed) return;
    if (data?.alive) {
      native = data;
      $("pin").setAttribute("aria-pressed", String(data.pinned));
    } else message(data?.error || "Nie udało się przypiąć okna.");
  };
  poll();
}

$("full").onclick = () => document.documentElement.requestFullscreen().catch(() => message("Pełny ekran jest niedostępny."));
$("close-window").onclick = async () => {
  closePreview();
  if (token) {
    await fetch("/live/preview/open", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mode: "off", id: token }) }).catch(() => null);
  }
  window.close();
};
document.addEventListener("visibilitychange", refresh);
window.addEventListener("pagehide", event => {
  if (event.persisted) {
    stream.set(null);
    output?.active(false);
    audienceActive = false;
    latestVisual = null;
    showAudience();
  }
  else closePreview();
});
window.addEventListener("pageshow", refresh);

try {
  if (mode !== "tv") {
    const response = await fetch("/live/rig.json");
    if (!response.ok) throw new Error("rig");
    rig = await response.json();
  }
  if (!closed) openPreview();
} catch {
  message("Brak konfiguracji lamp. Sprawdź połączenie z Lighting Director.");
}
