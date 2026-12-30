// One picture of the sound for the timeline. Below the line the bass, above it the middle and on top of that the high
// bands, with white tips where something hits. Only the arithmetic and the drawing, without the page (waveform.test.mjs).
//
// Music carries several times more energy in the bass than anywhere else, so a picture of plain energy is all bass. The
// bands are levelled by fixed amounts (TILT), the same for every track: a track without hi-hats still shows none.

const TILT = { low: 1, mid: 1.9, high: 3.2 };        // measured on 20 of the owner's tracks: alike in a loud part
const OLD = { low: 0.85, mid: 0.8, high: 0.7 };      // older saved pictures know each band only against itself
export const WAVE = { low: "#4a6fa8", mid: "#4f9ba6", high: "#c79a5b", accent: "#d5dbe3" };
export const AXIS = 0.58;                            // where the line lies: bass needs less room than all the rest
const HOLD = 6;                                      // close up a hit is this many values wide (0.04 s), fading out
const LIFT = 0.72;                                   // quieter moments a little taller, so a break keeps its shape
const PEAK = 0.5;                                    // how strongly the loudest moments show behind the average

const running = v => { const s = new Float64Array(v.length + 1); for (let i = 0; i < v.length; i++) s[i + 1] = s[i] + v[i]; return s; };

/** The bands as heights 0..1 (`low` under the line, `mid` and `high` above it) and the hits; worked out once per track. */
export function prepare(w) {
  const n = w.n, accent = new Float32Array(n), bands = {};
  const display = ["low", "mid", "high"].every(k => w.display?.[k]?.length === n) ? w.display : null;
  for (const key of ["low", "mid", "high"]) {
    const from = display ? display[key] : w[key], gain = (display ? TILT : OLD)[key] / 255, out = bands[key] = new Float32Array(n);
    for (let i = 0; i < n; i++) out[i] = Math.min(1, display ? (from[i] * gain) ** LIFT : (from[i] / 255) ** 1.2 * gain * 255);
  }
  const lag = Math.max(1, Math.round(w.rate * 0.02)), loud = i => Math.max(bands.low[i], 0.55 * bands.mid[i] + 0.45 * bands.high[i]);
  let background = 0, last = -w.rate;
  for (let i = 0; i < n; i++) {
    const level = Math.max((w.peak?.[i] ?? 0) / 255 * 0.9, loud(i));
    if (w.display?.transient?.length === n) accent[i] = w.display.transient[i] / 255;
    else if (i >= lag) {
      const rise = Math.max(loud(i) - loud(i - lag), level - background - 0.18);
      if (rise > 0.12 && i - last >= w.rate * 0.07) { accent[i] = Math.min(1, rise * 2.2); last = i; }
    }
    background += (level - background) * (level > background ? 0.11 : 0.05);
  }
  return { rate: w.rate, n, ...bands, accent, sums: { low: running(bands.low), mid: running(bands.mid), high: running(bands.high) } };
}

/** `W` columns of the seconds s0..s1. low, mid, high: the average height, over a few columns when a column is longer
 *  than a value (else every beat would flicker against the pixels); lowPeak, restPeak: the loudest moment; accent. */
export function columns(p, s0, s1, W) {
  const out = Object.fromEntries(["low", "mid", "high", "lowPeak", "restPeak", "accent"].map(key => [key, new Float32Array(W)]));
  const per = (s1 - s0) / W * p.rate, a0 = s0 * p.rate, rest = (m, t) => 0.55 * m + 0.45 * t;
  out.near = per < 1; out.far = Math.min(1, Math.max(0, (per / p.rate - 0.02) / 0.1));       // 0 close up, 1 a whole track
  for (let x = 0; x < W; x++) {
    if (per < 1) {                                        // closer than the values lie: a smooth line between them
      const at = a0 + (x + 0.5) * per - 0.5, i = Math.floor(at), f = at - i;
      if (at < -0.5 || at > p.n - 0.5) continue;
      const a = Math.max(0, i), b = Math.min(p.n - 1, i + 1);
      for (const key of ["low", "mid", "high"]) out[key][x] = p[key][a] * (1 - f) + p[key][b] * f;
      for (let k = 0; k < HOLD; k++) out.accent[x] = Math.max(out.accent[x], (p.accent[b - k] ?? 0) * (1 - k / HOLD));
      out.lowPeak[x] = out.low[x]; out.restPeak[x] = rest(out.mid[x], out.high[x]);
      continue;
    }
    const from = Math.floor(a0 + x * per), i = Math.max(0, from), j = Math.min(p.n, Math.max(from + 1, Math.floor(a0 + (x + 1) * per)));
    if (j <= i) continue;
    const a = Math.max(0, Math.floor(i - per)), b = Math.min(p.n, Math.ceil(j + per));
    for (const key of ["low", "mid", "high"]) out[key][x] = (p.sums[key][b] - p.sums[key][a]) / (b - a);
    for (let k = i; k < j; k++) {
      out.lowPeak[x] = Math.max(out.lowPeak[x], p.low[k]);
      out.restPeak[x] = Math.max(out.restPeak[x], rest(p.mid[k], p.high[k]));
      out.accent[x] = Math.max(out.accent[x], p.accent[k]);
    }
  }
  return out;
}


// ---------------------------------------------------------------- drawing
// Straight into pixels: a whole timeline in about a millisecond, so scrolling and dragging stay smooth.
const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));

function ink(px, px32, W, H, x, y0, y1, rgb, a) {
  const top = Math.max(0, y0), end = Math.min(H, y1), from = Math.ceil(top), to = Math.floor(end);
  if (end <= top) return;
  const [r, g, b] = rgb;
  if (a >= 1) {
    const whole = (255 << 24 | b << 16 | g << 8 | r) >>> 0;
    for (let y = from, i = from * W + x; y < to; y++, i += W) px32[i] = whole;
  } else for (let y = from; y < to; y++) part(px, W, x, y, a, r, g, b);
  if (from > to) return part(px, W, x, to, (end - top) * a, r, g, b);
  if (from > top) part(px, W, x, from - 1, (from - top) * a, r, g, b);
  if (to < end) part(px, W, x, to, (end - to) * a, r, g, b);
}
function part(px, W, x, y, a, r, g, b) {                 // an edge: over what is there already
  const i = (y * W + x) * 4, under = px[i + 3] / 255 * (1 - a), all = a + under;
  if (all <= 0) return;
  px[i] = (r * a + px[i] * under) / all; px[i + 1] = (g * a + px[i + 1] * under) / all;
  px[i + 2] = (b * a + px[i + 2] * under) / all; px[i + 3] = all * 255;
}

const [LOW, MID, HIGH, HIT] = ["low", "mid", "high", "accent"].map(key => rgb(WAVE[key]));

export function paint(px, c, W, H) {
  const px32 = new Uint32Array(px.buffer, px.byteOffset, W * H);
  const axis = Math.round(H * AXIS), up = axis - 3, down = H - axis - 1;
  for (let x = 0; x < W; x++) {
    const low = c.low[x] * down, mid = 0.55 * c.mid[x] * up, high = 0.45 * c.high[x] * up;
    const deep = c.lowPeak[x] * down, tall = c.restPeak[x] * up;
    if (deep + tall <= 0) continue;
    if (deep > low) ink(px, px32, W, H, x, axis + low, axis + deep, LOW, PEAK);
    if (tall > mid + high) ink(px, px32, W, H, x, axis - tall, axis - mid - high, HIGH, PEAK);
    ink(px, px32, W, H, x, axis, axis + low, LOW, 1);
    ink(px, px32, W, H, x, axis - mid, axis, MID, 1);
    ink(px, px32, W, H, x, axis - mid - high, axis - mid, HIGH, 1);
    if (c.accent[x] >= 0.24) {                            // over a whole track there is a hit in every column: fainter there
      const top = Math.max(tall, mid + high), tip = 2 + 0.2 * c.accent[x] * up;
      ink(px, px32, W, H, x, axis - Math.min(up + 2, top + tip * 0.5), axis - top + tip * 0.5, HIT, (0.5 + 0.5 * c.accent[x]) * (1 - 0.35 * c.far));
    }
  }
}
