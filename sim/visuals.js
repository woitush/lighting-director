// The display follows the show's musical position and has no access to transport or lamp commands.
const BANKS = {
  intro: ["mgławica", "#67a9ff", "#9d71e2", .28],
  groove: ["orbitale", "#49d6bd", "#4875ed", .53],
  break: ["horyzont", "#747cde", "#bb76d5", .23],
  build: ["wznoszenie", "#aa70fc", "#ef77aa", .71],
  drop: ["pryzmat", "#71b9fa", "#f7b76b", 1],
  outro: ["odpływ", "#6996d3", "#5da492", .22],
};
const DEFAULT_CONTROL = { hold: false, black: false, step: 0 };
const clamp = (n, lo, hi) => Math.min(hi, Math.max(lo, n));
const MAX_GAP_MS = 600;
const ACCENT_LENGTH = .16, ACCENT_RISE = .019, ACCENT_HOLD = .038;

export function visualBlack(visual) {
  return visual?.control?.black === true || visual?.laser_only === true || visual?.stage_dark === true;
}

function accentLevel(age) {
  if (age < 0 || age >= ACCENT_LENGTH) return 0;
  if (age < ACCENT_RISE) return age / ACCENT_RISE;
  return age < ACCENT_HOLD ? 1 : ((ACCENT_LENGTH - age) / (ACCENT_LENGTH - ACCENT_HOLD)) ** 2;
}

function swatch(value, fallback) {
  if (typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value)) return value;
  if (!Array.isArray(value) || value.length < 3 || !value.slice(0, 3).every(Number.isFinite)) return fallback;
  const scale = value.every(n => n <= 1) ? 255 : 1;
  if (value.slice(0, 3).every(n => n * scale < 32)) return fallback;
  return "#" + value.slice(0, 3).map(n => Math.round(clamp(n * scale, 0, 255)).toString(16).padStart(2, "0")).join("");
}

export function visualTimeline({ reducedMotion } = {}) {
  const media = globalThis.matchMedia?.("(prefers-reduced-motion: reduce)");
  const reduce = reducedMotion ?? (() => media?.matches === true);
  let event = {}, received = 0, held = null, previousStep = 0, display = null;
  let position = 1, speed = 0, source, previousBar, lastDrawn = 1, floor = -Infinity;
  const accents = new Map();
  const positionAt = t => position + speed * clamp((t - received) / 1000, 0, MAX_GAP_MS / 1000);

  function remember(incoming, playing) {
    if (!playing) { accents.clear(); return; }
    // Queued events can arrive again. Their absolute musical position keeps the
    // envelope continuous, and each ID can only have one entry at a time.
    for (const [id, cue] of accents) if (cue.bar < position - .25) accents.delete(id);
    if (!Array.isArray(incoming)) return;
    for (const cue of incoming) {
      if (!cue || !["string", "number"].includes(typeof cue.id)
          || !Number.isFinite(cue.bar) || !Number.isFinite(cue.strength)
          || cue.bar < floor || cue.bar < position - .25 || cue.bar > position + 2) continue;
      if (!accents.has(cue.id)) accents.set(cue.id, { bar: cue.bar, strength: clamp(cue.strength, 0, 1), kind: cue.kind });
    }
  }

  function push(data, t) {
    const v = data.visual || {}, track = data.track || {};
    const raw = v.bar ?? data.looks_bar ?? position;
    const incoming = Number.isFinite(raw) && raw > 0 ? raw : 1;
    const rate = v.bars_per_second ?? (track.bpm || 0) / 240;
    const nextSpeed = (v.playing ?? data.playing) && Number.isFinite(rate) ? clamp(rate, 0, 1.5) : 0;
    const nextSource = v.source_id ?? v.accent_source ?? JSON.stringify([track.name, v.audience?.title, data.rhythm?.deck]);
    const sameClock = display && nextSource === source && nextSpeed === speed && incoming === previousBar
      && visualBlack(v) === visualBlack(event);
    const again = !speed || visualBlack(event);
    const expected = positionAt(t), drift = incoming - expected;
    const reset = !sameClock && (!display || nextSource !== source || t - received > MAX_GAP_MS
      || (speed > 0 && (incoming < position - .035 || Math.abs(drift) > .14)));
    if (reset || again) {
      accents.clear();
      // On seek or after a pause/dark passage, do not replay the tail of a cue
      // the viewer did not cross. Allow a cue exactly at the first new frame.
      floor = incoming - .0001;
    }
    const playing = nextSpeed > 0 && !visualBlack(v);
    // Suppress minor clock jitter on one source without accumulating lag or
    // smoothing a seek. Exact paused positions are always authoritative.
    if (!sameClock) {
      position = reset || again || !playing ? incoming : Math.max(lastDrawn, expected + drift * .55);
      received = t;
      lastDrawn = position;
    }
    previousBar = incoming;
    speed = nextSpeed;
    source = nextSource;
    event = v;
    remember(v.accents, playing);
    const control = v.control || DEFAULT_CONTROL;
    const step = control.step || 0;
    const section = (typeof v.section === "string" ? v.section : v.section?.kind) ?? track.section;
    const key = Object.hasOwn(BANKS, section) ? section : "intro";
    const localBar = Math.max(0, (v.section_bar ?? position) - (v.section?.start_bar ?? v.start_bar ?? 1));
    const variant = (Math.floor(localBar / 8) + step) % 4;
    if (control.hold) {
      if (!held) held = display || { key, variant };
      held = { key: held.key, variant: (held.variant + step - previousStep + 4) % 4 };
    } else held = null;
    previousStep = step;
    display = held || { key, variant };
  }
  function frame(t) {
    const { key, variant } = display || { key: "intro", variant: 0 };
    const [label, primary, secondary, energy] = BANKS[key];
    const positionNow = positionAt(t);
    if (t >= received) lastDrawn = Math.max(lastDrawn, positionNow);
    const beat = (positionNow - 1) * 4;
    const black = visualBlack(event);
    const moving = speed > 0 && t - received <= MAX_GAP_MS && !black;
    let accent = 0;
    if (moving) {
      for (const cue of accents.values()) {
        const gain = cue.kind === "manual" ? 1 : event.accent_gains?.[cue.kind];
        const strength = cue.strength * (Number.isFinite(gain) ? clamp(gain, 0, 1) : 1);
        accent = Math.max(accent, strength * accentLevel((positionNow - cue.bar) / speed));
      }
    }
    const hits = event.hits;
    const accented = Array.isArray(hits) ? hits.some(Boolean) : typeof hits === "object" && hits ? Object.values(hits).some(Boolean) : !!hits;
    const timed = Array.isArray(event.accents);
    const rhythmGain = event.accent_gains
      ? clamp(Math.max(event.accent_gains.kick ?? 1, event.accent_gains.clap ?? 1, event.accent_gains.hat ?? 1), 0, 1)
      : 1;
    return {
      key, label, variant, beat, energy, black, accent, reducedMotion: reduce(),
      pulse: moving ? Math.exp(-(beat % 1) * 5) * (timed ? .38 : accented ? 1 : .65) * rhythmGain : 0,
      colors: [swatch(event.colors?.[0], primary), swatch(event.colors?.[1], secondary)],
    };
  }
  return { push, frame };
}

export function drawVisual(ctx, width, height, { key, beat, energy, variant, pulse, accent = 0, colors, black, reducedMotion = false }) {
  ctx.globalAlpha = 1;
  ctx.fillStyle = black ? "#000" : "#080913";
  ctx.fillRect(0, 0, width, height);
  if (black) return;
  ctx.save();
  ctx.translate(width * .5, height * .5);
  const unit = Math.min(width, height) * .5;
  const phase = reducedMotion ? .08 : beat * (.025 + energy * .01);
  const accents = reducedMotion ? accent * .16 : accent;
  const edges = key === "drop" ? 6 + variant : key === "build" ? 4 + variant : 44;
  const rings = Math.round(7 + 7 * energy);
  ctx.lineWidth = Math.max(1, unit * .0024);
  for (let i = 0; i < rings; i++) {
    const distance = (i / rings + phase) % 1;
    const radius = unit * (.08 + distance * (1.72 + energy * .22));
    ctx.strokeStyle = colors[(i + variant) % 2];
    ctx.globalAlpha = (1 - distance) * (.16 + .26 * energy + pulse * .16 + accents * .23);
    ctx.beginPath();
    for (let k = 0; k < edges; k++) {
      const a = k * 2 * Math.PI / edges + variant * .2 + phase * .4 + i * (key === "drop" ? .072 : .01);
      const sway = key === "break" || key === "outro" ? .84 : 1 + .07 * Math.sin(a * 3 + phase);
      const x = Math.cos(a) * radius * (1.12 + variant * .13) * sway;
      const y = Math.sin(a) * radius * (key === "break" ? .4 : .84) + Math.sin(phase * 2 + i * .42) * unit * .12;
      if (k) ctx.lineTo(x, y); else ctx.moveTo(x, y);
    }
    ctx.closePath();
    ctx.stroke();
  }
  if (key === "build" || key === "drop" || key === "groove") {
    ctx.lineWidth *= 1.7;
    for (let i = 0; i < 12; i++) {
      const a = i * Math.PI / 6 + phase + variant * .22;
      const r = unit * (.19 + (reducedMotion ? 0 : pulse * .10 + accents * .12));
      ctx.globalAlpha = .18 + .19 * energy + pulse * .15 + accents * .24;
      ctx.strokeStyle = colors[i % 2];
      ctx.beginPath();
      ctx.moveTo(Math.cos(a) * r, Math.sin(a) * r);
      ctx.lineTo(Math.cos(a + .1) * r * 2.4, Math.sin(a + .1) * r * 2.4);
      ctx.stroke();
    }
  }
  ctx.restore();
}
