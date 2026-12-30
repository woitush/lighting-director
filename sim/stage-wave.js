import { decodeStageWave, prepareStageWave, stageWaveTiles } from "./stage-wave-data.js?v=rolling";

const WAVES = new Map(), MAX_WAVES = 4;
const WINDOW_SECONDS = 9, FPS = 30, MAX_AHEAD = 0.6;
const CENTER = 0.5;

/** Place the fixed playhead over the reported time; blank space before and after the track stays blank. */
export function waveWindow(seconds, length, width) {
  const left = seconds - WINDOW_SECONDS * CENTER;
  const start = Math.max(0, left), end = Math.min(length, left + WINDOW_SECONDS);
  const scale = width / WINDOW_SECONDS;
  return { start, end, x: (start - left) * scale, width: Math.max(0, end - start) * scale };
}

async function audienceWave(track, signal) {
  const response = await fetch(`/live/audience/wave?${new URLSearchParams({ id: track })}`, { signal });
  return { wave: response.ok && response.status !== 204 ? await response.json() : null, retry: response.status === 204 };
}

/** Render the visible window from one prerendered strip. No analysis or layout reads while it scrolls. */
export function stageWave(canvas, loadWave = audienceWave) {
  const ctx = canvas.getContext("2d");
  if (!ctx) return { push() {}, clear() {} };
  const reduce = window.matchMedia("(prefers-reduced-motion: reduce)");
  let id, wave, pending, retryAt, strip, stripWave, lastInfo;
  let anchor, anchorAt, rate, playing, painted, frame = 0, lastDraw = -Infinity;

  function position(now) {
    const advance = playing && !reduce.matches ? Math.min(MAX_AHEAD, Math.max(0, (now - anchorAt) / 1000)) * rate : 0;
    return Math.max(0, Math.min(wave.length_s, anchor + advance));
  }

  function draw(now) {
    if (!strip || !Number.isFinite(anchor)) return;
    const seconds = position(now), { width, height } = canvas;
    if (seconds === painted) return;
    painted = seconds;
    lastDraw = now;
    ctx.clearRect(0, 0, width, height);
    const slice = waveWindow(seconds, wave.length_s, width);
    if (slice.width > 0) strip.paint(ctx, slice.start, slice.end, slice.x, slice.width, height);
  }

  function moving(now) {
    return playing && !reduce.matches && !document.hidden && !!strip && Number.isFinite(anchor)
      && now - anchorAt < MAX_AHEAD * 1000 && position(now) < wave.length_s;
  }

  function tick(now) {
    frame = 0;
    if (document.hidden || !wave) return;
    if (now - lastDraw >= 1000 / FPS - 1) draw(now);
    if (moving(now)) frame = requestAnimationFrame(tick);
  }

  function update(now, immediate = false) {
    if (document.hidden || !strip) return;
    const active = moving(now);
    if (!active && frame) { cancelAnimationFrame(frame); frame = 0; }
    if (immediate || !active && now - lastDraw >= 1000 / FPS - 1) draw(now);
    if (!frame && active) frame = requestAnimationFrame(tick);
  }

  function resize() {
    if (!wave || canvas.hidden) return;
    const dpr = Math.min(1.5, window.devicePixelRatio || 1);
    const w = Math.round(canvas.clientWidth * dpr), h = 2 * Math.round(canvas.clientHeight * dpr / 2);
    if (w <= 0 || h <= 0) return;
    if (strip && stripWave === wave && canvas.width === w && canvas.height === h) return;
    if (!strip || stripWave !== wave || canvas.height !== h) {
      strip = stageWaveTiles(wave, h);
      stripWave = wave;
    }
    canvas.width = w;
    canvas.height = h;
    painted = undefined;
    update(performance.now(), true);
  }

  function show(found) {
    wave = found;
    canvas.hidden = false;
    resize();
  }

  async function load(track) {
    const task = pending = new AbortController();
    const signal = AbortSignal.any([task.signal, AbortSignal.timeout(10000)]);
    const result = await loadWave(track, signal).catch(() => null);
    if (pending !== task) return;
    pending = null;
    retryAt = !result || result.retry ? performance.now() + 2000 : Infinity;
    const decoded = decodeStageWave(result?.wave);
    const found = decoded && prepareStageWave(decoded);
    if (!found) return;
    WAVES.set(track, found);
    if (WAVES.size > MAX_WAVES) WAVES.delete(WAVES.keys().next().value);
    show(found);
  }

  function clear() {
    pending?.abort();
    if (frame) cancelAnimationFrame(frame);
    frame = 0;
    id = wave = pending = strip = stripWave = lastInfo = null;
    anchor = painted = undefined;
    playing = false;
    lastDraw = -Infinity;
    retryAt = 0;
    canvas.hidden = true;
  }

  new ResizeObserver(resize).observe(canvas);
  function onVisibilityChange() {
    if (document.hidden || reduce.matches) {
      if (frame) cancelAnimationFrame(frame);
      frame = 0;
    }
    if (!document.hidden) update(performance.now(), true);
  }
  document.addEventListener("visibilitychange", onVisibilityChange);
  reduce.addEventListener("change", onVisibilityChange);
  clear();
  return {
    clear,
    push(visual, trackSeconds) {
      const info = visual?.audience;
      const track = typeof info?.wave_id === "string" && info.wave_id;
      if (!track || visual.control?.black === true || visual.laser_only === true || document.hidden) {
        if (id) clear();
        return;
      }
      if (track !== id) { clear(); id = track; }
      const now = performance.now(), seconds = Number.isFinite(info.position_s) ? info.position_s : trackSeconds;
      const changed = info !== lastInfo;
      const wasPlaying = playing;
      if (changed && Number.isFinite(seconds)) {
        lastInfo = info;
        const nextRate = Number.isFinite(info.rate) ? Math.max(0.1, Math.min(4, info.rate)) : 1;
        const nextPlaying = Boolean(info.playing);
        const expected = Number.isFinite(anchor) ? anchor + (playing ? (now - anchorAt) / 1000 * rate : 0) : seconds;
        const drift = seconds - expected;
        // Glide over tiny packet jitter. A seek or a pause is exact immediately.
        anchor = nextPlaying && playing && Math.abs(drift) < 0.14 ? expected + drift * 0.35 : seconds;
        anchorAt = now;
        rate = nextRate;
        playing = nextPlaying;
      }
      if (!wave && WAVES.has(id)) show(WAVES.get(id));
      if (!wave && info.peak) {
        const found = decodeStageWave(info);
        if (found) show(prepareStageWave(found));
      }
      if ((!wave || info.needs_detail && !WAVES.has(id)) && !pending && now >= retryAt) load(id);
      update(now, changed && (playing !== wasPlaying || !playing));
    },
  };
}
