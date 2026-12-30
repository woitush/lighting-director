const BANDS = ["low", "mid", "high"];
const MAX_SOURCE_SAMPLES = 180000;  // 20 minutes at the analysis rate of 150 Hz
const DETAIL = 110, MAX_TILE_WIDTH = 2048;

function readRow(row) {
  if (row instanceof Uint8Array) return row.length <= MAX_SOURCE_SAMPLES ? row : null;
  if (typeof row !== "string" || row.length > Math.ceil(MAX_SOURCE_SAMPLES / 3) * 4) return null;
  try { return Uint8Array.from(atob(row), char => char.charCodeAt(0)); }
  catch { return null; }
}

export function decodeStageWave(payload) {
  const length_s = payload?.length_s;
  if (!Number.isFinite(length_s) || length_s <= 0) return null;
  const peak = readRow(payload.peak);
  if (!peak?.length) return null;
  const rows = BANDS.map(name => readRow(payload.bands?.[name]));
  return { peak, length_s, bands: rows.every(row => row?.length === peak.length) ? rows : null,
    relative: payload.band_scale === "relative" };
}

const spectralPower = Float32Array.from({ length: 256 }, (_, n) => (n / 255) ** 2);
const activityPower = Float32Array.from(spectralPower, n => n * n);
const mix = (a, b, amount) => a + (b - a) * amount;
const PALETTE = [
  [["#2473ff", "#1249e5"], ["#27caff", "#86f5ff"], ["#f09a28", "#ffda79"]],
  [["#2473ff", "#09268e"], ["#1ebdff", "#2460c2"], ["#ffbd67", "#b56321"]],
];
const SILVER = [
  [["#c4f1ff", "#308de8"], ["#c4f1ff", "#308de8"], ["#c4f1ff", "#308de8"]],
  [["#9ddaff", "#194aaf"], ["#9ddaff", "#194aaf"], ["#9ddaff", "#194aaf"]],
];

/** Analyse actual energy and attacks once. Local texture keeps mastered drops readable. */
export function prepareStageWave(wave) {
  const { peak, length_s, bands, relative } = wave;
  const n = peak.length, hz = n / length_s;
  const radius = new Float32Array(n), lower = new Float32Array(n);
  const bass = new Float32Array(n), mids = new Float32Array(n);
  const attacks = new Float32Array(n);
  const lut = relative ? activityPower : spectralPower;
  const weights = relative ? [0.50, 0.33, 0.17] : [1, 1, 1];
  const lag = Math.max(1, Math.round(hz * 0.018));
  const gap = Math.max(1, Math.round(hz * 0.038));
  const follow = 1 - Math.exp(-1 / (0.10 * hz));
  let background = spectralPower[peak[0]], lastAttack = -gap;
  for (let i = 0; i < n; i++) {
    const level = spectralPower[peak[i]];
    const body = Math.pow(mix(background, level, 0.69), 0.75);
    const l = bands ? lut[bands[0][i]] * weights[0] : 0;
    const m = bands ? lut[bands[1][i]] * weights[1] : 0;
    const h = bands ? lut[bands[2][i]] * weights[2] : 0;
    const energy = l + m + h;
    const rms = Math.sqrt(energy);
    const presence = energy ? (m + h) / energy : 0;
    const rise = Math.max(0, level - spectralPower[peak[Math.max(0, i - lag)]]);
    // Keep headroom above the mastered body. The narrow tips follow real short peaks, not the beatgrid.
    const contour = !relative && bands ? mix(body, Math.min(1, rms ** 0.85), 0.32) : body;
    const core = Math.min(0.94, contour * (0.66 + 0.17 * presence) + rise * 0.23);
    radius[i] = core;
    lower[i] = core * (0.96 - 0.12 * presence);
    if (energy > 0) {
      bass[i] = Math.sqrt(l / energy);
      mids[i] = Math.sqrt((l + m) / energy);
    }
    if (i - lastAttack >= gap && rise > 0.075 && contour > 0.12) {
      attacks[i] = Math.min(1, (rise - 0.035) * 2.7 + 0.12);
      lastAttack = i;
    }
    background += (level - background) * follow;
  }
  return { radius, lower, bass, mids, attacks, length_s, spectral: Boolean(bands) };
}

const interpolate = (row, index, next, fraction) => mix(row[index], row[next], fraction);

/** Cache only nearby pieces. Each tile is drawn at audio-sample resolution with subpixel vector edges. */
export function stageWaveTiles(wave, height, createCanvas = () => document.createElement("canvas")) {
  const width = Math.max(1, Math.min(wave.radius.length, Math.ceil(wave.length_s * DETAIL)));
  const tileWidth = Math.min(MAX_TILE_WIDTH, Math.max(1, Math.ceil(12 * width / wave.length_s)));
  const tiles = new Map(), middle = height / 2, limit = Math.max(1, middle - 2);
  const palette = wave.spectral ? PALETTE : SILVER;

  function makeTile(offset) {
    const span = Math.min(tileWidth, width - offset);
    const canvas = createCanvas();
    canvas.width = span + 2;
    canvas.height = height;
    const ctx = canvas.getContext("2d");
    const top = new Float32Array(span + 2), bottom = new Float32Array(span + 2);
    const upperBass = new Float32Array(span + 2), lowerBass = new Float32Array(span + 2);
    const upperMid = new Float32Array(span + 2), lowerMid = new Float32Array(span + 2), attacks = new Float32Array(span + 2);
    for (let x = 0; x < top.length; x++) {
      const sample = Math.max(0, Math.min(wave.radius.length - 1, (offset + x - 0.5) * wave.radius.length / width - 0.5));
      const i = Math.floor(sample), j = Math.min(wave.radius.length - 1, i + 1), f = sample - i;
      top[x] = interpolate(wave.radius, i, j, f) * limit;
      bottom[x] = interpolate(wave.lower, i, j, f) * limit;
      const bass = interpolate(wave.bass, i, j, f), mid = interpolate(wave.mids, i, j, f);
      // The top makes mid/high detail easier to see; the lower half gives the bass its own silhouette.
      upperBass[x] = bass ** 1.65;
      upperMid[x] = mid ** 1.35;
      lowerBass[x] = bass ** 0.77;
      lowerMid[x] = mid ** 0.89;
      attacks[x] = interpolate(wave.attacks, i, j, f);
    }

    function band(heights, shares, direction, colors) {
      const paint = ctx.createLinearGradient(0, middle, 0, middle + direction * limit);
      paint.addColorStop(0, colors[0]);
      paint.addColorStop(0.86, colors[1]);
      paint.addColorStop(1, colors[1]);
      ctx.fillStyle = paint;
      ctx.beginPath();
      ctx.moveTo(-0.5, middle);
      for (let x = 0; x < heights.length; x++) {
        const heightAtX = heights[x] * (shares ? shares[x] : 1);
        ctx.lineTo(x - 0.5, middle + direction * heightAtX);
      }
      ctx.lineTo(heights.length - 1.5, middle);
      ctx.closePath();
      ctx.fill();
    }
    for (const [heights, bass, mid, direction, colors] of [
      [top, upperBass, upperMid, -1, palette[0]], [bottom, lowerBass, lowerMid, 1, palette[1]],
    ]) {
      if (wave.spectral) {
        band(heights, null, direction, colors[2]);
        band(heights, mid, direction, colors[1]);
        band(heights, bass, direction, colors[0]);
      } else band(heights, null, direction, colors[0]);
    }

    // Soft, narrow attack tips above the body. The untouched part of the tile stays transparent.
    ctx.strokeStyle = "#f3fbff";
    ctx.lineWidth = 0.9;
    for (let x = 1; x <= span; x++) if (attacks[x] > 0.16 && attacks[x] >= attacks[x - 1] && attacks[x] >= attacks[x + 1]) {
      const reach = attacks[x] * limit * 0.31;
      ctx.globalAlpha = 0.22 + 0.64 * attacks[x];
      ctx.beginPath();
      ctx.moveTo(x - 0.5, middle - top[x] + 1.2);
      ctx.lineTo(x - 0.5, Math.max(1, middle - top[x] - reach));
      ctx.stroke();
    }
    return canvas;
  }

  function tile(index) {
    if (!tiles.has(index)) {
      tiles.set(index, makeTile(index * tileWidth));
      if (tiles.size > 5) tiles.delete(tiles.keys().next().value);
    }
    return tiles.get(index);
  }

  return {
    paint(ctx, start, end, x, screenWidth, screenHeight) {
      const from = start * width / wave.length_s, to = end * width / wave.length_s;
      const scale = screenWidth / (to - from);
      const first = Math.floor(from / tileWidth), last = Math.ceil(to / tileWidth) - 1;
      for (let index = first; index <= last; index++) {
        const offset = index * tileWidth, canvas = tile(index);
        const a = Math.max(offset, from), b = Math.min(offset + canvas.width - 2, to), piece = b - a;
        if (piece > 0) ctx.drawImage(canvas, a - offset + 1, 0, piece, height, x + (a - from) * scale, 0, piece * scale, screenHeight);
      }
    },
  };
}
