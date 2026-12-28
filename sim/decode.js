// Inverse of lightshow.engine.to_dmx: 512 DMX values -> what each lamp does.
// Room coordinates: x along wall A, y into the room, z up (metres).

const WHEEL_RGB = {
  white: [1, 1, 1], red: [1, 0, 0], cyan: [0, 1, 1], orange: [1, 0.5, 0],
  blue: [0, 0, 1], yellow: [1, 1, 0], green: [0, 1, 0], magenta: [1, 0, 1],
};

const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const unit = v => { const n = Math.sqrt(dot(v, v)) || 1; return v.map(x => x / n); };

// The hand-aimed spots move a direction a little; same as rig._pull.
function pull(v, mount) {
  let total = 0;
  const out = [0, 0, 0];
  for (const { want, got } of mount.anchors || []) {
    const angle = Math.acos(Math.max(-1, Math.min(1, dot(v, want)))) * 180 / Math.PI;
    const weight = Math.exp(-((angle / 20) ** 2));
    total += weight;
    for (let k = 0; k < 3; k++) out[k] += weight * (got[k] - want[k]);
  }
  return out.map(x => x / Math.max(1, total));
}

// Where a head that hangs at an angle really shines; same as rig.head_direction.
function mountedDirection(h, mount, pan16, tilt16) {
  const rad = Math.PI / 180, down = mount.axis_down_deg * rad, side = mount.side_deg * rad;
  const n = [Math.cos(down) * Math.cos(side), Math.cos(down) * Math.sin(side), -Math.sin(down)];
  const u = [-Math.sin(side), Math.cos(side), 0];
  const w = [n[1] * u[2] - n[2] * u[1], n[2] * u[0] - n[0] * u[2], n[0] * u[1] - n[1] * u[0]];
  const around = (mount.pan_zero_deg - (pan16 / 65535 - 0.5) * h.pan_range_deg) * rad * (h.pan_reversed ? -1 : 1);
  const away = (tilt16 / 65535 - 0.5) * h.tilt_range_deg * rad;
  const beam = [0, 1, 2].map(k => Math.cos(away) * n[k]
    + Math.sin(away) * (Math.cos(around) * u[k] + Math.sin(around) * w[k]));
  let seen = beam;
  for (let i = 0; i < 12; i++) { const p = pull(seen, mount); seen = unit(beam.map((x, k) => x - p[k])); }
  return seen;
}

// What is known about this head: its own numbers, else those all heads share; same as rig.head_of.
export const headOf = (cal, key) => cal.heads?.[key] || cal.head;

export function headDirection(cal, pan16, tilt16, key) {
  const h = headOf(cal, key);
  const mount = (h.mounts || {})[key];
  if (mount) return mountedDirection(h, mount, pan16, tilt16);
  const az = (pan16 / 65535 * h.pan_range_deg + h.pan_offset_deg) * Math.PI / 180;
  const tilt = tilt16 / 65535 * h.tilt_range_deg;
  const fromDown = (h.tilt_zero_down ? tilt : 180 - tilt) * Math.PI / 180;
  return [Math.sin(fromDown) * Math.cos(az), Math.sin(fromDown) * Math.sin(az), -Math.cos(fromDown)];
}

function wheelColor(wheel, value) {
  let best = "white", bestDist = Infinity;
  for (const [name, v] of Object.entries(wheel)) {
    const d = Math.abs(v - value);
    if (d < bestDist) { best = name; bestDist = d; }
  }
  return WHEEL_RGB[best] || [1, 1, 1];
}

export function decode(dmx, rig) {
  const cal = rig.calibration;
  const at = address => address === undefined ? 0 : dmx[address - 1];          // a simple lamp may not have the channel
  const out = {};
  for (const f of rig.fixtures) {
    const ch = f.channels, [lo, hi] = f.dimmer || [0, 255];
    const level = address => address !== undefined && at(address) >= lo && at(address) <= hi ? (at(address) - lo) / (hi - lo) : 0;
    if (f.kind === "par" || f.kind === "par_uv") {
      const uv = ch.uv ? at(ch.uv) / 255 : 0;
      let color = [at(ch.red) / 255, at(ch.green) / 255, at(ch.blue) / 255], intensity = level(ch.intensity);
      if (ch.intensity === undefined) { intensity = Math.max(...color); if (intensity > 0) color = color.map(c => c / intensity); }     // the colours carry the level
      out[f.key] = { kind: f.kind, intensity, uv, color, dir: null, on: intensity > 0 };
    } else if (f.kind === "head") {
      const open = ch.shutter === undefined || at(ch.shutter) === headOf(cal, f.key).shutter_open;
      const intensity = open ? level(ch.dimmer) : 0;
      const pan = (at(ch.pan) << 8) | at(ch.pan_fine);
      const tilt = (at(ch.tilt) << 8) | at(ch.tilt_fine);
      out[f.key] = { kind: f.kind, intensity, color: ch.red !== undefined ? [at(ch.red) / 255, at(ch.green) / 255, at(ch.blue) / 255] : wheelColor(headOf(cal, f.key).wheel, at(ch.color_wheel)),
        dir: headDirection(cal, pan, tilt, f.key), turned: [pan, tilt], on: intensity > 0 };
    } else if (f.kind === "cob") {
      const intensity = level(ch.intensity);
      out[f.key] = { kind: f.kind, intensity, color: [1, 0.93, 0.85], dir: null, on: intensity > 0 };
    } else {
      let on = false;
      for (let a = f.start; a < f.start + f.width; a++) if (at(a)) on = true;
      out[f.key] = { kind: f.kind, intensity: on ? 1 : 0, color: [1, 1, 1], dir: null, on };
    }
  }
  return out;
}
