// One picture of the sound: the height says how loud it is, the shade what plays (bass, middle, top). Only the
// arithmetic and the drawing, without the page. Tested by waveform.test.mjs.
//
// The bands of /editor/wave come relative to each band's own loud parts and compressed (a square root), 150 a second.
// Modern tracks are pressed flat: their peak is the same in a drop and in a break. So the height is not the peak but
// the energy of the three bands together, spread out between the quiet and the loud parts of this very track.

const WEIGHT = { low: 0.5, mid: 0.32, high: 0.18 };       // how much of the height each band can make
const SPREAD = 1.5;                                       // > 1: quieter parts stand out lower

/** The bands as numbers 0..1 and the loudness of every value; worked out once per track. */
export function prepare(w) {
  const n = w.n, low = new Float32Array(n), mid = new Float32Array(n), high = new Float32Array(n), loud = new Float32Array(n);
  const lut = Float32Array.from({ length: 256 }, (_, v) => (v / 255) ** 1.6);
  for (let i = 0; i < n; i++) {
    low[i] = WEIGHT.low * lut[w.low[i]]; mid[i] = WEIGHT.mid * lut[w.mid[i]]; high[i] = WEIGHT.high * lut[w.high[i]];
    loud[i] = low[i] + mid[i] + high[i];
  }
  const top = Float32Array.from(loud).sort()[Math.floor((n - 1) * 0.985)] || 1;
  return { rate: w.rate, n, low, mid, high, loud, top };
}

/** `W` columns of the seconds s0..s1: `h` the height 0..1, `body` the average height under the column (the hits stand
 *  out above it) and the shares of the bands (`low` + `mid` + `high` = 1). */
export function columns(p, s0, s1, W) {
  const out = { h: new Float32Array(W), body: new Float32Array(W), low: new Float32Array(W), mid: new Float32Array(W), high: new Float32Array(W) };
  const per = (s1 - s0) / W * p.rate, a0 = s0 * p.rate;
  for (let x = 0; x < W; x++) {
    let l = 0, m = 0, t = 0, most = 0, mean = 0;
    if (per < 1) {                                        // closer than the values lie: a smooth line between them
      const at = a0 + (x + 0.5) * per - 0.5, i = Math.floor(at), f = at - i;
      if (at < -0.5 || at > p.n - 0.5) continue;
      const a = Math.max(0, i), b = Math.min(p.n - 1, i + 1);
      l = p.low[a] * (1 - f) + p.low[b] * f; m = p.mid[a] * (1 - f) + p.mid[b] * f; t = p.high[a] * (1 - f) + p.high[b] * f;
      most = mean = l + m + t;
    } else {
      const from = Math.floor(a0 + x * per), i = Math.max(0, from), j = Math.min(p.n, Math.max(from + 1, Math.floor(a0 + (x + 1) * per)));
      if (j <= i) continue;
      for (let k = i; k < j; k++) { l += p.low[k]; m += p.mid[k]; t += p.high[k]; if (p.loud[k] > most) most = p.loud[k]; }
      mean = (l + m + t) / (j - i);
    }
    const sum = l + m + t;
    if (sum <= 0) continue;
    out.h[x] = Math.min(1, most / p.top) ** SPREAD; out.body[x] = Math.min(1, mean / p.top) ** SPREAD;
    out.low[x] = l / sum; out.mid[x] = m / sum; out.high[x] = t / sum;
  }
  return out;
}


// ---------------------------------------------------------------- drawing
// Straight into pixels: a whole timeline in about a millisecond, so scrolling and dragging stay smooth.
const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
export const LOOKS = {
  shade: { name: "odcień", low: "#1f6bff", mid: "#38e0c8", high: "#ffffff" },
  layers: { name: "warstwy", low: "#2f7dff", mid: "#f0a43a", high: "#fff4dc" },
};
const RIM = 0.42;                                         // how strong the hits above the average are drawn

function ink(px, W, H, x, y0, y1, r, g, b, a) {          // one column from y0 to y1 (parts of a pixel get part of the ink)
  const px32 = ink.of === px ? ink.px32 : (ink.of = px, ink.px32 = new Uint32Array(px.buffer, px.byteOffset, W * H));
  const top = Math.max(0, y0), end = Math.min(H, y1), from = Math.ceil(top), to = Math.floor(end);
  const whole = (Math.round(a * 255) << 24 | b << 16 | g << 8 | r) >>> 0;
  for (let y = from, i = from * W + x; y < to; y++, i += W) px32[i] = whole;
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

/** Draws the columns into `px` (RGBA, W x H, transparent).
 *  "shade": one shape around the middle, every moment in one shade: the more bass the bluer, the more top the whiter.
 *  "layers": one hill from the bottom line; its layers show how much of it is bass (at the bottom), middle and top. */
export function paint(px, c, W, H, look) {
  const [L, M, T] = ["low", "mid", "high"].map(k => rgb(LOOKS[look][k]));
  for (let x = 0; x < W; x++) {
    if (!c.h[x]) continue;
    if (look === "layers") {
      const top = c.h[x] * (H - 1), body = c.body[x] * (H - 1), a = H - body, b = a + c.high[x] * body, d = b + c.mid[x] * body;
      ink(px, W, H, x, d, H, L[0], L[1], L[2], 1); ink(px, W, H, x, b, d, M[0], M[1], M[2], 1); ink(px, W, H, x, a, b, T[0], T[1], T[2], 1);
      if (top > body) ink(px, W, H, x, H - top, a, M[0], M[1], M[2], RIM);
      continue;
    }
    const l = c.low[x] ** 2.4, m = 1.35 * c.mid[x] ** 2.4, t = 5 * c.high[x] ** 2.4, s = l + m + t || 1;
    const [r, g, b] = [0, 1, 2].map(k => Math.round((L[k] * l + M[k] * m + T[k] * t) / s));
    const mid = H / 2, h = Math.max(0.6, c.h[x] * (mid - 1)), core = Math.max(0.6, c.body[x] * (mid - 1));
    ink(px, W, H, x, mid - core, mid + core, r, g, b, 1);
    if (h > core) { ink(px, W, H, x, mid - h, mid - core, r, g, b, RIM); ink(px, W, H, x, mid + core, mid + h, r, g, b, RIM); }
  }
}
